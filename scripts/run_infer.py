#!/usr/bin/env python3
"""Run AnySplat on a folder of images and export one PLY of 3D Gaussians.

Paths default to the repository layout:
    <repo>/AnySplat, <repo>/models/anysplat, <repo>/models/vggt-1b,
    <repo>/frames/classroom, <repo>/outputs

Optional: --frames N samples N images evenly (useful when VRAM is limited).
"""
import argparse
import os
import sys
import time
from pathlib import Path

# CUDA and the local AnySplat checkout must be configured before torch imports.
# ruff: noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ANYSPLAT_DIR = Path(os.environ.get("ANYSPLAT_DIR", ROOT / "AnySplat")).resolve()
ANYSPLAT_MODEL_DIR = Path(
    os.environ.get("ANYSPLAT_MODEL_DIR", ROOT / "models" / "anysplat")
).resolve()
VGGT_MODEL_DIR = Path(
    os.environ.get("VGGT_MODEL_DIR", ROOT / "models" / "vggt-1b")
).resolve()
FRAMES_DIR = Path(
    os.environ.get("FRAMES_DIR", ROOT / "frames" / "classroom")
).resolve()
OUT_DIR = Path(os.environ.get("OUT_DIR", ROOT / "outputs")).resolve()

# The inference path only needs these two local model directories.
if not (ANYSPLAT_MODEL_DIR / "model.safetensors").is_file():
    raise SystemExit(f"AnySplat weights not found: {ANYSPLAT_MODEL_DIR}")
if not (VGGT_MODEL_DIR / "model.safetensors").is_file():
    raise SystemExit(f"VGGT-1B weights not found: {VGGT_MODEL_DIR}")

os.environ["VGGT_MODEL_DIR"] = str(VGGT_MODEL_DIR)
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
sys.path.insert(0, str(ANYSPLAT_DIR))

import numpy as np
import torch
from src.model.model.anysplat import AnySplat
from src.model.ply_export import export_ply
from src.utils.image import process_image


def load_model():
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is not available")
    model = AnySplat.from_pretrained(str(ANYSPLAT_MODEL_DIR))
    return model.to("cuda").eval().requires_grad_(False)


def predict(model, paths):
    """Shared by the offline exporter and the resident service."""
    images = torch.stack([process_image(str(p)) for p in paths], 0).unsqueeze(0).to("cuda")
    print(f"[input] {tuple(images.shape)}", flush=True)
    start = time.perf_counter()
    with torch.no_grad():
        gaussians, pred_pose = model.inference((images + 1) * 0.5)
    torch.cuda.synchronize()
    print(f"[infer] {time.perf_counter()-start:.2f}s", flush=True)
    return gaussians, pred_pose


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--frames",
        type=int,
        default=None,
        help="use N evenly spaced frames (default: all frames)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=OUT_DIR / "classroom_gaussians.ply",
        help="output PLY path",
    )
    args = parser.parse_args()

    if not FRAMES_DIR.is_dir():
        raise SystemExit(f"Frames directory not found: {FRAMES_DIR}")

    paths = sorted(
        FRAMES_DIR / f
        for f in os.listdir(FRAMES_DIR)
        if f.lower().endswith((".jpg", ".jpeg", ".png"))
    )
    if not paths:
        raise SystemExit(f"No images in {FRAMES_DIR}")

    if args.frames is not None and args.frames < len(paths):
        idx = np.linspace(0, len(paths) - 1, args.frames).round().astype(int)
        paths = [paths[i] for i in idx]

    t0 = time.time()
    model = load_model()
    print(f"[load] {len(paths)} frames, model loaded in {time.time()-t0:.2f}s", flush=True)

    gaussians, pred_pose = predict(model, paths)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    export_ply(
        gaussians.means[0],
        gaussians.scales[0],
        gaussians.rotations[0],
        gaussians.harmonics[0],
        gaussians.opacities[0],
        args.out,
    )
    poses = {
        k: (v.detach().cpu() if torch.is_tensor(v) else v)
        for k, v in pred_pose.items()
    }
    torch.save(poses, args.out.parent / "classroom_poses.pt")

    print(f"[n_gaussians] {gaussians.means.shape[1]}", flush=True)
    print(f"[saved] {args.out} ({args.out.stat().st_size} bytes)", flush=True)
    print(f"[peak] {torch.cuda.max_memory_allocated()/1024**3:.2f} GiB", flush=True)


if __name__ == "__main__":
    main()
