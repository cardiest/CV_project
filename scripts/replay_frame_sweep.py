"""Replay reconstructions using the source-frame split matched to the input video."""

import argparse
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import imageio_ffmpeg
import numpy as np
from PIL import Image
from scipy.interpolate import interp1d
from scipy.spatial.transform import Rotation, Slerp
from skimage.metrics import structural_similarity

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "results" / "frame-sweep.json"


def decode(video, folder):
    subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-nostdin",
            "-loglevel",
            "error",
            "-i",
            str(video),
            "-enc_time_base",
            "demux",
            "-fps_mode",
            "passthrough",
            "-q:v",
            "2",
            str(folder / "%05d.jpg"),
        ],
        check=True,
    )


def interpolate(poses, times, test_times, size):
    """Interpolate camera centers and orientations in each reconstruction's own space."""
    c2w = poses["extrinsic"][0].cpu().numpy()
    intr = poses["intrinsic"][0].cpu().numpy()
    cameras = np.tile(np.eye(4), (len(test_times), 1, 1))
    rotations = Rotation.from_matrix(c2w[:, :3, :3])
    cameras[:, :3, :3] = Slerp(times, rotations)(test_times).as_matrix()
    cameras[:, :3, 3] = interp1d(times, c2w[:, :3, 3], axis=0)(test_times)
    k = interp1d(times, intr, axis=0)(test_times)
    k[:, :2] *= size
    return np.linalg.inv(cameras), k


def save_image(rgb, folder, index):
    pixels = np.rint(rgb * 255).astype(np.uint8)
    Image.fromarray(pixels).save(folder / f"{index:02d}.jpg", quality=94, subsampling=0)


def render(gaussians, cameras, references, folder, *, extra_metrics=None):
    import gsplat
    import torch

    # Some Windows environments have a local forward-only build.
    cache = ROOT / ".cache" / "gsplat_forward"
    if (cache / "csrc.pyd").exists():
        gsplat.__path__.append(str(cache))

    vm, k = [torch.tensor(x, dtype=torch.float32, device="cuda") for x in cameras]
    splats = [
        x.float().contiguous()
        for x in (
            gaussians.means[0],
            gaussians.rotations[0],
            gaussians.scales[0],
            gaussians.opacities[0].reshape(-1),
            gaussians.harmonics[0, ..., :1].transpose(1, 2),
        )
    ]
    size = references.shape[1]
    scores = []
    for i, reference in enumerate(references):
        rgb, _, _ = gsplat.rasterization(
            *splats,
            vm[i : i + 1],
            k[i : i + 1],
            size,
            size,
            sh_degree=0,
            packed=False,
            near_plane=1e-10,
            radius_clip=0.1,
            render_mode="RGB",
            rasterize_mode="classic",
        )
        output = rgb[0].clamp(0, 1).cpu().numpy()
        if not np.isfinite(output).all():
            raise ValueError(f"Invalid render at view {i}")
        mse = np.mean((output - reference) ** 2, dtype=np.float64)
        ssim = structural_similarity(
            output,
            reference,
            channel_axis=2,
            data_range=1.0,
            gaussian_weights=True,
            sigma=1.5,
            use_sample_covariance=False,
        )
        row = [float(-10 * np.log10(mse)), float(ssim)]
        if extra_metrics is not None:
            row.extend(extra_metrics(output, reference))
        scores.append(row)
        save_image(output, folder, i)
    return scores


def run_variant(model, tag, indices, frame, timestamps, tests, references, dest):
    import torch

    if indices != sorted(set(indices)) or set(indices).intersection(i for i, _ in tests):
        raise ValueError(f"Invalid or overlapping source indices for {tag}")
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    images = torch.stack([frame(i) for i in indices])[None].cuda()
    torch.cuda.synchronize()
    start = time.perf_counter()
    gaussians, poses = model.inference((images + 1) * 0.5)
    torch.cuda.synchronize()
    result = {
        "seconds": time.perf_counter() - start,
        "allocated_gib": torch.cuda.max_memory_allocated() / 2**30,
        "reserved_gib": torch.cuda.max_memory_reserved() / 2**30,
        "gaussians": gaussians.means.shape[1],
    }
    times = np.array([timestamps[i] for i in indices])
    cameras = interpolate(poses, times, [t for _, t in tests], references.shape[1])
    folder = dest / tag
    folder.mkdir()
    scores = render(gaussians, cameras, references, folder)
    result["psnr"], result["ssim"] = np.mean(scores, axis=0).tolist()
    print(tag, result, flush=True)
    result["per_view_psnr_ssim"] = scores
    (folder / "scores.json").write_text(json.dumps(result, indent=2), encoding="utf8")


def load_split(digest):
    data = json.loads(MANIFEST.read_text(encoding="utf8"))
    if digest != data["video_sha256"]:
        indoor = json.loads(MANIFEST.with_name("indoor-pilot.json").read_text(encoding="utf8"))
        if digest != indoor["video_sha256"]:
            return None
        for tag, selection in indoor["variants"].items():
            if not 2 <= len(selection["input"]) <= indoor["max_views"]:
                raise ValueError(f"Invalid indoor pilot entry for {tag}")
        return indoor
    pilot = json.loads(MANIFEST.with_name("selection-pilot.json").read_text(encoding="utf8"))
    if pilot["video_sha256"] != data["video_sha256"]:
        raise ValueError("Frame sweep and placement pilot use different source videos.")
    for tag, selection in pilot["variants"].items():
        if tag in data["variants"] or not 2 <= len(selection["input"]) <= pilot["max_views"]:
            raise ValueError(f"Invalid placement pilot entry for {tag}")
        data["variants"][tag] = selection
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("variants", nargs="+")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "frame-replay")
    args = parser.parse_args()
    data = load_split(hashlib.sha256(args.video.read_bytes()).hexdigest())
    if data is None:
        parser.error("Use a video matching a recorded split.")
    if set(args.variants) - data["variants"].keys():
        parser.error("Available variants for this video: " + ", ".join(data["variants"]))
    tags = list(dict.fromkeys(args.variants))
    replay(args.video, data, tags, args.out, parser)


def replay(video, data, tags, out, parser):
    """Run the requested selections with one decode and one model load."""
    if any((out / tag).exists() for tag in tags):
        parser.error("Use a different --out to preserve existing reconstructions.")
    ref_dir = out / "reference"
    source_id = ref_dir / "video.sha256"
    if ref_dir.exists() and (
        not source_id.is_file() or source_id.read_text().strip() != data["video_sha256"]
    ):
        parser.error("Use a new --out. The existing references cannot be matched to this video.")

    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        os.environ["FRAMES_DIR"] = tmp
        if (ROOT / "tools" / "AnySplat").is_dir():
            os.environ.setdefault("ANYSPLAT_DIR", str(ROOT / "tools" / "AnySplat"))
        os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "backend:native")
        os.environ.setdefault("OMP_NUM_THREADS", "8")
        from run_infer import ANYSPLAT_MODEL_DIR, AnySplat, process_image, torch

        def frame(i):
            return process_image(str(folder / f"{i + 1:05d}.jpg"))

        decode(video, folder)
        if len(list(folder.glob("*.jpg"))) != len(data["source_seconds"]):
            raise ValueError("Decoded frame count differs from the recorded source timeline.")
        tests = data["test_source_and_seconds"]
        truth = torch.stack([frame(i) for i, _ in tests]).permute(0, 2, 3, 1)
        # Restore exact 8-bit reference values after AnySplat input normalization.
        references = ((truth + 1) * 127.5).round().numpy() / 255
        ref_dir.mkdir(parents=True, exist_ok=True)
        source_id.write_text(data["video_sha256"], encoding="ascii")
        for i, image in enumerate(references):
            save_image(image, ref_dir, i)
        model = AnySplat.from_pretrained(str(ANYSPLAT_MODEL_DIR)).cuda().eval()
        with torch.no_grad():
            for tag in tags:
                run_variant(
                    model,
                    tag,
                    data["variants"][tag]["input"],
                    frame,
                    data["source_seconds"],
                    tests,
                    references,
                    out,
                )


if __name__ == "__main__":
    main()
