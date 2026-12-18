#!/usr/bin/env python3
"""Measure peak CUDA memory for different numbers of AnySplat input frames."""
import os
import sys
import time
from pathlib import Path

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

os.environ["VGGT_MODEL_DIR"] = str(VGGT_MODEL_DIR)
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
sys.path.insert(0, str(ANYSPLAT_DIR))

import torch
from src.model.model.anysplat import AnySplat
from src.utils.image import process_image


def main() -> None:
    paths = sorted(
        FRAMES_DIR / f
        for f in os.listdir(FRAMES_DIR)
        if f.lower().endswith((".jpg", ".jpeg", ".png"))
    )
    model = AnySplat.from_pretrained(str(ANYSPLAT_MODEL_DIR))
    model = model.to("cuda").eval()
    for p in model.parameters():
        p.requires_grad = False
    torch.cuda.synchronize()
    print(f"after_load allocated={torch.cuda.memory_allocated()/1024**3:.2f} GiB", flush=True)

    for n in [8, 16, 24, 31]:
        if n > len(paths):
            continue
        idx = list(range(n))
        imgs = torch.stack([process_image(str(paths[i])) for i in idx], 0).unsqueeze(0).to("cuda")
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats()
        t = time.time()
        with torch.no_grad():
            g, _ = model.inference((imgs + 1) * 0.5)
        torch.cuda.synchronize()
        print(
            f"N={n} time={time.time()-t:.2f}s "
            f"peak={torch.cuda.max_memory_allocated()/1024**3:.2f} GiB "
            f"gauss={g.means.shape[1]}",
            flush=True,
        )
        del imgs, g


if __name__ == "__main__":
    main()
