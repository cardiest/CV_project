"""Compare two-profile packing routes on frozen adaptive reconstructions."""

import argparse
import json
import os
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import cv2
import numpy as np
from plyfile import PlyData

import quality_pilot as q
from gaussian_packing import common_count

METHODS = ("base", "shared", "uniform", "prune")
PRUNE_TO = 1 << 22


def prune(source, target):
    """Experimental G2 prefilter on canonical logit opacity and log scales."""
    data = PlyData.read(source)
    v = data["vertex"].data
    if len(v) <= PRUNE_TO:
        raise ValueError("This ablation requires more than 2^22 input Gaussians")
    score = -np.logaddexp(0, -v["opacity"]) + 0.3 * (v["scale_0"] + v["scale_1"] + v["scale_2"])
    cut = len(v) - PRUNE_TO
    keep = np.zeros(len(v), dtype=bool)
    keep[np.argpartition(score, cut)[cut:]] = True
    data["vertex"].data = v[keep]
    data.write(target)


def transform(folder, log, *args):
    subprocess.run(
        ["node", q.CLI, *args],
        cwd=folder,
        check=True,
        timeout=1200,
        stdout=log,
        stderr=subprocess.STDOUT,
    )


def pack(source, folder, method):
    folder.mkdir(parents=True)
    stage = {}
    profiles = {}
    with (folder / "cli.log").open("wb") as log:
        start = time.perf_counter()

        def record(label):
            nonlocal start
            end = time.perf_counter()
            stage[label] = end - start
            start = end

        n = len(PlyData.read(source)["vertex"].data)
        largest = max(q.BUDGETS.values())
        if n < largest:
            raise ValueError("This comparison requires both full output budgets")
        if method == "prune":
            prune(source, folder / "pruned.ply")
            source = folder / "pruned.ply"
            n = PRUNE_TO
            record("prune")
        checkpoint = common_count(n, largest)
        if method != "base" and checkpoint < n:
            action = "--decimate" if method == "uniform" else "--decimate-adaptive"
            transform(folder, log, source, action, str(checkpoint), "common.ply")
            source = folder / "common.ply"
            if len(PlyData.read(source)["vertex"].data) != checkpoint:
                raise ValueError("Unexpected intermediate count")
            record("shared")
        for name, budget in q.BUDGETS.items():
            ply = folder / (name + ".ply")
            if checkpoint == largest and source == folder / "common.ply" and budget == largest:
                ply = source
            else:
                transform(folder, log, source, "--decimate-adaptive", str(budget), ply)
            record(name + "_merge")
            target = folder / (name + ".sog")
            transform(folder, log, "--gpu", "cpu", "--sog-version", "3", ply, target)
            with ZipFile(target) as archive:
                meta = json.loads(archive.read("meta.json"))
                if archive.testzip() or meta["version"] != 3 or meta["count"] != budget:
                    raise ValueError("Invalid packed profile")
            profiles[name] = dict(
                count=budget, bytes=target.stat().st_size, sha256=q.sha256(target)
            )
            record(name + "_pack")
    return dict(stage=stage, profiles=profiles)


def same_payload(a, b):
    """Compare SOG contents, ignoring ZIP timestamps."""
    with ZipFile(a) as left, ZipFile(b) as right:
        return sorted(left.namelist()) == sorted(right.namelist()) and all(
            left.read(key) == right.read(key) for key in left.namelist()
        )


def regional_errors(output, reference):
    """RGB error on the strongest 10% of reference gradients and in high-error tiles."""
    gray = cv2.cvtColor(reference.astype(np.float32), cv2.COLOR_RGB2GRAY)
    gradient = cv2.magnitude(cv2.Sobel(gray, cv2.CV_32F, 1, 0), cv2.Sobel(gray, cv2.CV_32F, 0, 1))
    error = np.abs(output - reference).mean(axis=2) * 255
    edges = gradient >= np.percentile(gradient, 90)
    h, w = error.shape
    # The frozen renderer produces 448 x 448 images.
    tiles = error.reshape(h // 16, 16, w // 16, 16).mean(axis=(1, 3))
    return error[edges].mean(), np.percentile(tiles, 95)


def evaluate(source, folders, video, scratch):
    """Use the same photographs, camera poses and renderer as the selection pilot."""
    os.environ.setdefault("ANYSPLAT_DIR", str(q.ROOT / "tools/AnySplat"))
    os.environ["FRAMES_DIR"] = str(scratch)
    os.environ.setdefault("OMP_NUM_THREADS", "8")
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "backend:native")
    from run_infer import process_image, torch

    prior = json.loads((source / "scores.json").read_text(encoding="utf8"))
    if q.sha256(video) != prior["video_sha256"]:
        raise ValueError("Video does not match the frozen reconstruction")
    split = q.load_split(prior["video_sha256"])
    tests = split["test_source_and_seconds"]
    q.decode(video, scratch)
    photos = [process_image(str(scratch / f"{i + 1:05d}.jpg")) for i, _ in tests]
    truth = torch.stack(photos).permute(0, 2, 3, 1)
    refs = ((truth + 1) * 127.5).round().numpy() / 255
    poses = torch.load(source / "classroom_poses.pt", map_location="cpu", weights_only=True)
    times = np.asarray(split["source_seconds"])[prior["input"]]
    cameras = q.interpolate(poses, times, [t for _, t in tests], refs.shape[1])
    for folder in folders:
        stats = json.loads((folder / "times.json").read_text(encoding="utf8"))
        result = {}
        with (folder / "decode.log").open("wb") as log:
            for name, budget in q.BUDGETS.items():
                sog = folder / (name + ".sog")
                old = source / sog.name
                if q.sha256(old) != prior["profiles"][name]["sha256"] or (
                    q.sha256(sog) != stats["profiles"][name]["sha256"]
                ):
                    raise ValueError("Unexpected SOG digest")
                decoded = scratch / f"{folder.parent.name}-{name}.ply"
                transform(folder, log, "--gpu", "cpu", sog, decoded)
                splats = q.load_splats(decoded, raw=False)
                if splats.means.shape[1] != budget:
                    raise ValueError("Incorrect decoded count")
                preview = folder / name
                preview.mkdir(exist_ok=True)
                scores = np.asarray(
                    q.render(splats, cameras, refs, preview, extra_metrics=regional_errors)
                )
                del splats
                if not np.isfinite(scores).all():
                    raise ValueError("Invalid render scores")
                result[name] = dict(
                    payload_equal=same_payload(old, sog),
                    psnr=scores[:, 0].round(6).tolist(),
                    ssim=scores[:, 1].round(7).tolist(),
                    edge_mae=scores[:, 2].round(6).tolist(),
                    tile_p95_mae=scores[:, 3].round(6).tolist(),
                )
                print(folder, name, result[name]["payload_equal"], scores.mean(axis=0), flush=True)
        (folder / "scores.json").write_text(json.dumps(result, allow_nan=False), encoding="utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source", type=Path, help="Frozen quality pilot group, e.g. classroom/adaptive"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--methods", nargs="+", choices=METHODS, default=METHODS)
    parser.add_argument(
        "--evaluate", type=Path, metavar="VIDEO", help="Score existing packages only"
    )
    args = parser.parse_args()
    source = args.source.resolve()
    folders = {m: args.out.resolve() / m / source.parent.name for m in args.methods}
    if args.evaluate:
        with TemporaryDirectory() as tmp:
            evaluate(source, folders.values(), args.evaluate.resolve(), Path(tmp))
    else:
        for method, folder in folders.items():
            stats = pack(source / "canonical.ply", folder, method)
            (folder / "times.json").write_text(json.dumps(stats, indent=2), encoding="utf8")
            print(folder, stats["stage"], flush=True)


if __name__ == "__main__":
    main()
