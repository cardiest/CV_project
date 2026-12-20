#!/usr/bin/env python3
"""
CPU-only keyframe quality selection for AnySplat input frames.

Why this tool exists:
- The existing pipeline extracts frames at 2 FPS and samples up to 31 frames
  evenly by index.
- It does not filter out motion-blurred or over/under-exposed frames.
- This offline utility ranks frames by sharpness and exposure, then selects
  a target number of frames while preserving temporal coverage.

It does not modify server/, web/, deploy/, or scripts/run_infer.py.
It only reads extracted images and writes selected copies + a JSON report.
"""

import argparse
import json
import shutil
from pathlib import Path

import numpy as np

try:
    from PIL import Image, ImageFilter
except ImportError as exc:
    raise SystemExit("Pillow is required: pip install Pillow") from exc


IMAGE_EXTS = (".jpg", ".jpeg", ".png")


def laplacian_variance(gray: np.ndarray) -> float:
    """Sharpness proxy: variance of the 4-neighbor Laplacian."""
    if gray.shape[0] < 3 or gray.shape[1] < 3:
        return 0.0
    lap = (
        -4.0 * gray[1:-1, 1:-1]
        + gray[:-2, 1:-1]
        + gray[2:, 1:-1]
        + gray[1:-1, :-2]
        + gray[1:-1, 2:]
    )
    return float(lap.var())


def exposure_stats(gray: np.ndarray) -> dict:
    mean = float(gray.mean())
    over = float((gray >= 250.0).mean())
    under = float((gray <= 5.0).mean())
    return {
        "brightness_mean": round(mean, 4),
        "overexposed_ratio": round(over, 6),
        "underexposed_ratio": round(under, 6),
    }


def exposure_penalty(stats: dict) -> float:
    mean = stats["brightness_mean"]
    over = stats["overexposed_ratio"]
    under = stats["underexposed_ratio"]

    penalty = 0.0
    if mean < 40.0:
        penalty += 2.0 * (40.0 - mean) / 40.0
    elif mean > 215.0:
        penalty += 2.0 * (mean - 215.0) / 40.0
    if over > 0.20:
        penalty += 2.0 * (over - 0.20)
    if under > 0.20:
        penalty += 2.0 * (under - 0.20)
    return penalty


def load_frame_info(path: Path, index: int) -> dict:
    with Image.open(path) as img:
        gray = np.asarray(img.convert("L"), dtype=np.float32)

    sharp = laplacian_variance(gray)
    stats = exposure_stats(gray)
    return {
        "index": index,
        "file": path.name,
        "sharpness_laplacian_var": round(sharp, 4),
        "sharpness_log": round(float(np.log1p(sharp)), 6),
        "exposure_penalty": round(exposure_penalty(stats), 6),
        "brightness_mean": stats["brightness_mean"],
        "overexposed_ratio": stats["overexposed_ratio"],
        "underexposed_ratio": stats["underexposed_ratio"],
    }


def select_keyframes(frames: list[dict], target_count: int) -> list[dict]:
    """Select target_count frames across contiguous temporal segments."""
    n = len(frames)
    if target_count >= n:
        for f in frames:
            f["selected"] = True
            f["segment"] = 0
        return frames

    sharp = np.array([f["sharpness_laplacian_var"] for f in frames], dtype=np.float64)
    scores = np.array(
        [f["sharpness_log"] - f["exposure_penalty"] for f in frames],
        dtype=np.float64,
    )

    median_sharp = float(np.median(sharp))
    median_score = float(np.median(scores))

    # 相对质量过滤：避免把明显模糊/过曝/欠曝帧选进来；
    # 同时保留兜底，若有效帧不足 target_count，则按分数取前 target_count 个。
    valid = np.ones(n, dtype=bool)
    if median_sharp > 1.0:
        valid &= sharp >= 0.25 * median_sharp
    valid &= scores >= (median_score - 2.0)

    if int(valid.sum()) < target_count:
        order = np.argsort(scores)[::-1]
        valid = np.zeros(n, dtype=bool)
        valid[order[:target_count]] = True

    valid_indices = np.flatnonzero(valid)
    groups = np.array_split(valid_indices, target_count)

    selected_indices = set()
    segment_of_index = {}
    for seg_id, group in enumerate(groups):
        if len(group) == 0:
            continue
        best_local = int(np.argmax(scores[group]))
        best_index = int(group[best_local])
        selected_indices.add(best_index)
        for idx in group:
            segment_of_index[int(idx)] = seg_id

    for i, f in enumerate(frames):
        f["quality_score"] = round(float(scores[i]), 6)
        f["selected"] = i in selected_indices
        f["segment"] = segment_of_index.get(i, -1)
        if not valid[i]:
            f["rejected_by_quality_filter"] = True

    return frames


def export_selected(
    frames: list[dict],
    input_dir: Path,
    output_dir: Path,
) -> list[str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    selected = [f for f in frames if f["selected"]]

    written = []
    for out_idx, f in enumerate(selected, start=1):
        src = input_dir / f["file"]
        suffix = src.suffix.lower()
        dst = output_dir / f"{out_idx:05d}{suffix}"
        shutil.copy2(src, dst)
        f["output_file"] = dst.name
        written.append(dst.name)
    return written


def run_self_test(base_dir: Path) -> None:
    """Generate synthetic frames with blur/exposure defects and test selection."""
    rng = np.random.default_rng(42)
    input_dir = base_dir / "synthetic_frames"
    output_dir = base_dir / "synthetic_selected"
    input_dir.mkdir(parents=True, exist_ok=True)

    n_frames = 31
    for i in range(n_frames):
        h, w = 256, 256
        yy, xx = np.mgrid[0:h, 0:w]
        # Moving high-contrast pattern + mild noise so frames differ.
        pattern = (
            ((xx + i * 3) % 64 < 12) | ((yy + i * 2) % 80 < 10)
        ).astype(np.float32) * 180.0 + 40.0
        pattern += rng.normal(0, 8.0, size=(h, w))
        arr = np.clip(pattern, 0, 255).astype(np.uint8)
        img = Image.fromarray(arr, mode="L").convert("RGB")

        # Inject defects: periodic blur, one heavily overexposed frame.
        if i == 10:
            img = Image.new("RGB", (w, h), (255, 255, 255))
        elif i % 5 == 0 and i != 0:
            img = img.filter(ImageFilter.GaussianBlur(radius=6))

        img.save(input_dir / f"frame_{i+1:05d}.jpg", quality=90)

    frames = []
    paths = sorted(input_dir.glob("*"))
    for idx, p in enumerate(paths):
        frames.append(load_frame_info(p, idx))

    target = 16
    frames = select_keyframes(frames, target)
    export_selected(frames, input_dir, output_dir)

    metrics_path = output_dir / "selection_metrics.json"
    report = {
        "self_test": True,
        "input_dir": str(input_dir),
        "output_dir": str(output_dir),
        "input_count": len(frames),
        "target_count": target,
        "selected_count": sum(1 for f in frames if f["selected"]),
        "frames": frames,
    }
    metrics_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    selected_files = sorted(p.name for p in output_dir.glob("*.jpg"))
    assert len(selected_files) == target, f"Expected {target}, got {len(selected_files)}"
    # The overexposed synthetic frame should not be selected.
    overexposed_selected = [
        f for f in frames if f["file"] == "frame_00011.jpg" and f["selected"]
    ]
    assert not overexposed_selected, "Overexposed synthetic frame should be skipped"

    print(f"[self-test] generated {n_frames} synthetic frames")
    print(f"[self-test] selected {len(selected_files)} frames -> {output_dir}")
    print(f"[self-test] metrics -> {metrics_path}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Select clear, well-exposed keyframes from extracted AnySplat frames."
    )
    parser.add_argument("--input-dir", type=Path, help="Directory of extracted frames")
    parser.add_argument("--output-dir", type=Path, help="Directory for selected frames")
    parser.add_argument(
        "--target-count",
        type=int,
        default=16,
        help="Number of frames to select (default: 16)",
    )
    parser.add_argument(
        "--metrics-out",
        type=Path,
        default=None,
        help="Optional path for selection_metrics.json",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Generate synthetic frames and verify the selection logic",
    )
    args = parser.parse_args()

    if args.self_test:
        run_self_test(Path(__file__).resolve().parent / "_self_test")
        return

    if not args.input_dir or not args.output_dir:
        parser.error("--input-dir and --output-dir are required unless --self-test is used")

    paths = sorted(
        p for p in args.input_dir.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    )
    if not paths:
        raise SystemExit(f"No image frames found in {args.input_dir}")

    frames = [load_frame_info(p, i) for i, p in enumerate(paths)]
    frames = select_keyframes(frames, max(1, args.target_count))
    export_selected(frames, args.input_dir, args.output_dir)

    metrics_path = args.metrics_out or (args.output_dir / "selection_metrics.json")
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "input_dir": str(args.input_dir),
        "output_dir": str(args.output_dir),
        "input_count": len(frames),
        "target_count": args.target_count,
        "selected_count": sum(1 for f in frames if f["selected"]),
        "frames": frames,
    }
    metrics_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(
        f"[select] input={len(frames)} target={args.target_count} "
        f"selected={report['selected_count']} -> {args.output_dir}"
    )
    print(f"[select] metrics -> {metrics_path}")


if __name__ == "__main__":
    main()