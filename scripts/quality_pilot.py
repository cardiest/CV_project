"""Compare 2 fps, adaptive and matched uniform inputs before and after SOG compression."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZipFile

import cv2
import imageio_ffmpeg
import numpy as np
from plyfile import PlyData

from replay_frame_sweep import ROOT, decode, interpolate, load_split, render, save_image
from frame_selection import adaptive_frames
from selection_pilot import candidates

SERVER = ROOT / "server"
CLI = SERVER / "node_modules/@playcanvas/splat-transform/bin/cli.mjs"
BUDGETS = {"lite": 250_000, "quality": 1_000_000}
GROUPS = ("baseline", "adaptive", "uniform")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def selections(video, split):
    """Recompute the recommended selector and verify against the frozen input IDs."""
    cv2.setNumThreads(4)
    cv2.setRNGSeed(42)
    source = split.get("candidate_source") or split["variants"]["a94"]["input"]
    images = candidates(video)
    test = [i for i, _ in split["test_source_and_seconds"]]
    if len(images) != len(source) or set(source).intersection(test):
        raise ValueError("Incorrect candidate pool or test overlap")
    ids, reason = adaptive_frames(images, policy="floor")
    k = len(ids)
    chosen = [source[i] for i in ids]
    if reason or chosen != split["variants"][f"h{k}"]["input"]:
        raise ValueError("The adaptive inputs differ from the recorded hybrid path")
    uniform = [source[i] for i in np.linspace(0, len(source) - 1, k).round().astype(int)]
    if uniform != split["variants"][f"u{k}"]["input"]:
        raise ValueError("Incorrect uniform control")
    groups = {
        "baseline": split["variants"]["b24" if "baseline_source" in split else "u31"]["input"],
        "adaptive": chosen,
        "uniform": uniform,
    }
    for inputs in groups.values():
        if not set(inputs) <= set(source) or not inputs[0] < test[0] < test[-1] < inputs[-1]:
            raise ValueError("Inputs do not bracket test images")
    return groups


def verify_baseline(video, frames, inputs):
    """Check JPEGs and sampling phase against the original 2 fps worker command."""
    with TemporaryDirectory() as scratch:
        tmp = Path(scratch)
        subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-nostdin",
                "-loglevel",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-f",
                "mov",
                "-i",
                video,
                "-map",
                "0:v:0",
                "-an",
                "-sn",
                "-dn",
                "-vf",
                "fps=2",
                "-frames:v",
                "120",
                "-q:v",
                "2",
                tmp / "%05d.jpg",
            ],
            check=True,
        )
        actual = sorted(tmp.glob("*.jpg"))
        if len(actual) != len(inputs) or len(actual) > 31:
            raise ValueError("Unexpected baseline count")
        for file, i in zip(actual, inputs):
            if file.read_bytes() != (frames / f"{i + 1:05d}.jpg").read_bytes():
                raise ValueError(f"Baseline JPEG mismatch at source frame {i}")


def build(folder, frames, ids):
    folder.mkdir()
    chosen = folder / "inputs"
    chosen.mkdir()
    for i in ids:
        shutil.copyfile(frames / f"{i + 1:05d}.jpg", chosen / f"{i:05d}.jpg")
    env = dict(os.environ, FRAMES_DIR=str(chosen), OMP_NUM_THREADS="8")
    env.setdefault("ANYSPLAT_DIR", str(ROOT / "tools/AnySplat"))
    env.setdefault("PYTORCH_CUDA_ALLOC_CONF", "backend:native")

    def run(*args):
        subprocess.run(args, cwd=folder, env=env, check=True, timeout=1200)

    print(folder.name, "inputs", len(ids), flush=True)
    run(
        sys.executable,
        "-u",
        ROOT / "scripts/run_infer.py",
        "--frames",
        str(len(ids)),
        "--out",
        folder / "scene.ply",
    )
    run(sys.executable, SERVER / "prepare.py", folder)
    for profile, limit in BUDGETS.items():
        ply, sog = folder / f"{profile}.ply", folder / f"{profile}.sog"
        run("node", CLI, "canonical.ply", "--decimate-adaptive", str(limit), ply)
        run("node", CLI, "--gpu", "cpu", "--sog-version", "3", ply, sog)
        with ZipFile(sog) as archive:
            meta = json.loads(archive.read("meta.json"))
            if archive.testzip() or meta["version"] != 3 or not 0 < meta["count"] <= limit:
                raise ValueError(f"Invalid package for {profile}")
        run("node", CLI, "--gpu", "cpu", sog, folder / f"decoded-{profile}.ply")
        print(folder.name, profile, meta["count"], "Gaussians", flush=True)


def load_splats(path, *, raw):
    """Convert the original AnySplat export or a decoded SOG to gsplat parameters."""
    import torch

    vertices = PlyData.read(path)["vertex"].data

    def fields(*keys):
        return torch.from_numpy(np.stack([vertices[k] for k in keys], axis=1)).cuda()[None]

    if raw:
        # Match the one-time quaternion permutation in server/prepare.py.
        rotation = fields("rot_1", "rot_2", "rot_3", "rot_0")
        alpha = fields("opacity")
    else:
        rotation = fields("rot_0", "rot_1", "rot_2", "rot_3")
        alpha = (
            fields("opacity_linear")
            if "opacity_linear" in vertices.dtype.names
            else fields("opacity").sigmoid()
        )
    return SimpleNamespace(
        means=fields("x", "y", "z"),
        rotations=rotation,
        scales=fields("scale_0", "scale_1", "scale_2").exp(),
        opacities=alpha,
        harmonics=fields("f_dc_0", "f_dc_1", "f_dc_2")[..., None],
    )


def score_model(folder, ids, times, test_times, references):
    import torch

    poses = torch.load(folder / "classroom_poses.pt", map_location="cpu", weights_only=True)
    cameras = interpolate(poses, np.asarray(times)[ids], test_times, references.shape[1])
    scores = {}
    for profile in ("raw", *BUDGETS):
        path = folder / ("scene.ply" if profile == "raw" else f"decoded-{profile}.ply")
        splats = load_splats(path, raw=profile == "raw")
        count = splats.means.shape[1]
        preview = folder / profile
        preview.mkdir()
        values = np.asarray(render(splats, cameras, references, preview))
        del splats
        row = dict(
            gaussians=count,
            mean_psnr=float(values[:, 0].mean()),
            mean_ssim=float(values[:, 1].mean()),
            psnr_p10=float(np.percentile(values[:, 0], 10)),
            psnr=values[:, 0].round(6).tolist(),
            ssim=values[:, 1].round(7).tolist(),
        )
        if profile != "raw":
            archive = folder / f"{profile}.sog"
            with ZipFile(archive) as package:
                if (
                    count != json.loads(package.read("meta.json"))["count"]
                    or count > BUDGETS[profile]
                ):
                    raise ValueError(f"Decoded count mismatch for {profile}")
            row.update(bytes=archive.stat().st_size, sha256=sha256(archive))
        print(folder.name, profile, row["mean_psnr"], row["mean_ssim"], flush=True)
        scores[profile] = row
    return scores


def paired_quality(adaptive, control):
    """Compare the same held-out images, without pooling clips or averaging dB ratios."""
    result = {}
    for metric in ("psnr", "ssim"):
        if len(adaptive[metric]) != len(control[metric]) or not adaptive[metric]:
            raise ValueError(f"Expected nonempty paired {metric} samples")
        diff = np.asarray(adaptive[metric]) - control[metric]
        if not np.isfinite(diff).all():
            raise ValueError(f"Nonfinite paired {metric} samples")
        result[metric] = {
            "mean_gain": adaptive[f"mean_{metric}"] - control[f"mean_{metric}"],
            "median_gain": float(np.median(diff)),
            "improved_views": int((diff > 0).sum()),
        }
    result["p10_gain"] = adaptive["psnr_p10"] - control["psnr_p10"]
    return result


def summarize(out):
    """Join outputs from separate group runs after verifying split and input identity."""
    inputs = json.loads((out / "inputs.json").read_text(encoding="utf8"))
    split = load_split(inputs["video_sha256"])
    tests = split["test_source_and_seconds"]
    profiles = {}
    for name in GROUPS:
        data = json.loads((out / name / "scores.json").read_text(encoding="utf8"))
        if (
            data["input"] != inputs["inputs"][name]
            or data["video_sha256"] != inputs["video_sha256"]
        ):
            raise ValueError(f"Input mismatch for {name}")
        profiles[name] = data["profiles"]
        profiles[name]["raw"]["bytes"] = (out / name / "scene.ply").stat().st_size
        for key, row in profiles[name].items():
            if len(row["psnr"]) != len(tests) or len(row["ssim"]) != len(tests):
                raise ValueError(f"Incomplete evaluation for {name} {key}")
    paired = {
        profile: {
            control: paired_quality(profiles["adaptive"][profile], profiles[control][profile])
            for control in ("baseline", "uniform")
        }
        for profile in ("raw", *BUDGETS)
    }
    return dict(**inputs, test_source_and_seconds=tests, profiles=profiles, adaptive_vs=paired)


def evaluate(out, frames, split, groups):
    os.environ.setdefault("ANYSPLAT_DIR", str(ROOT / "tools/AnySplat"))
    os.environ["FRAMES_DIR"] = str(frames)
    os.environ.setdefault("OMP_NUM_THREADS", "8")
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "backend:native")
    from run_infer import process_image, torch

    tests = split["test_source_and_seconds"]
    images = [process_image(str(frames / f"{i + 1:05d}.jpg")) for i, _ in tests]
    truth = torch.stack(images).permute(0, 2, 3, 1)
    references = ((truth + 1) * 127.5).round().numpy() / 255
    ref_dir = out / "reference"
    ref_dir.mkdir(exist_ok=True)
    for i, rgb in enumerate(references):
        save_image(rgb, ref_dir, i)
    for name, ids in groups.items():
        folder = out / name
        scores = score_model(
            folder, ids, split["source_seconds"], [t for _, t in tests], references
        )
        result = dict(video_sha256=split["video_sha256"], input=ids, profiles=scores)
        (folder / "scores.json").write_text(json.dumps(result, allow_nan=False), encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--evaluate", action="store_true", help="Score previously built profiles")
    parser.add_argument("--groups", nargs="+", choices=GROUPS, default=GROUPS)
    args = parser.parse_args()
    args.groups = list(dict.fromkeys(args.groups))
    video = args.video.resolve()
    split = load_split(sha256(video))
    if split is None:
        parser.error("Use one of the recorded videos")
    out = args.out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    groups = selections(video, split)
    manifest = dict(video_sha256=split["video_sha256"], inputs=groups)
    stamp = out / "inputs.json"
    if stamp.exists() and json.loads(stamp.read_text(encoding="utf8")) != manifest:
        parser.error("Output directory belongs to a different selection")
    if args.evaluate:
        if not stamp.exists() or any(
            not (out / name / "decoded-quality.ply").is_file()
            or (out / name / "scores.json").exists()
            for name in args.groups
        ):
            parser.error("Select built groups without scores")
    elif any((out / name).exists() for name in args.groups):
        parser.error("Select a fresh output directory or unbuilt groups")
    with TemporaryDirectory() as scratch:
        frames = Path(scratch)
        decode(video, frames)
        if len(list(frames.glob("*.jpg"))) != len(split["source_seconds"]):
            raise ValueError("Unexpected decoded frame count")
        verify_baseline(video, frames, groups["baseline"])
        if args.evaluate:
            evaluate(out, frames, split, {name: groups[name] for name in args.groups})
            if all((out / name / "scores.json").is_file() for name in GROUPS):
                (out / "summary.json").write_text(
                    json.dumps(summarize(out), indent=2, allow_nan=False), encoding="utf8"
                )
            return
        stamp.write_text(json.dumps(manifest, indent=2), encoding="utf8")
        for name in args.groups:
            build(out / name, frames, groups[name])


if __name__ == "__main__":
    main()
