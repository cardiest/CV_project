#!/usr/bin/env python3
"""
CPU-only rendered image quality comparison utility.

Computes PSNR, SSIM (grayscale luminance), MAE, RMSE and max absolute error
between reference and test rendered images. Supports single image pairs or
paired image directories, and can save optional difference heatmaps.

Designed to support offline evaluation described in docs/ARCHITECTURE:
- compare uniformly sampled vs quality-selected frames
- compare lite vs quality SOG renders
- compare raw vs compressed renders under a fixed camera
"""

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")


def load_rgb_float(path: Path) -> np.ndarray:
    with Image.open(path) as img:
        rgb = img.convert("RGB")
        arr = np.asarray(rgb, dtype=np.float32)
    if arr.ndim != 3 or arr.shape[2] != 3:
        raise ValueError(f"Unexpected image shape {arr.shape} for {path}")
    return arr


def rgb_to_gray(arr: np.ndarray) -> np.ndarray:
    # Standard ITU-R BT.601 luma weights
    return (
        0.299 * arr[:, :, 0]
        + 0.587 * arr[:, :, 1]
        + 0.114 * arr[:, :, 2]
    ).astype(np.float32)


def _gaussian_kernel_1d(size: int = 11, sigma: float = 1.5) -> np.ndarray:
    ax = np.arange(size, dtype=np.float32) - (size - 1) / 2.0
    kernel = np.exp(-(ax ** 2) / (2.0 * sigma ** 2))
    kernel /= kernel.sum()
    return kernel


def _conv1d(img: np.ndarray, kernel: np.ndarray, axis: int) -> np.ndarray:
    pad = len(kernel) // 2
    h, w = img.shape
    if axis == 0:
        padded = np.pad(img, ((pad, pad), (0, 0)), mode="reflect")
        out = np.zeros_like(img, dtype=np.float32)
        for i, k in enumerate(kernel):
            out += k * padded[i:i + h, :]
        return out
    else:
        padded = np.pad(img, ((0, 0), (pad, pad)), mode="reflect")
        out = np.zeros_like(img, dtype=np.float32)
        for i, k in enumerate(kernel):
            out += k * padded[:, i:i + w]
        return out


def _gaussian_filter(img: np.ndarray) -> np.ndarray:
    h, w = img.shape
    size = 11
    # For very small images, shrink odd window to fit reflect padding safely
    if min(h, w) < size:
        size = max(3, (min(h, w) // 2) * 2 + 1)
    kernel = _gaussian_kernel_1d(size=size, sigma=1.5)
    tmp = _conv1d(img, kernel, axis=0)
    return _conv1d(tmp, kernel, axis=1)


def compute_ssim(gray_ref: np.ndarray, gray_test: np.ndarray) -> float:
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2

    mu_x = _gaussian_filter(gray_ref)
    mu_y = _gaussian_filter(gray_test)

    mu_x_sq = mu_x * mu_x
    mu_y_sq = mu_y * mu_y
    mu_xy = mu_x * mu_y

    sigma_x_sq = _gaussian_filter(gray_ref * gray_ref) - mu_x_sq
    sigma_y_sq = _gaussian_filter(gray_test * gray_test) - mu_y_sq
    sigma_xy = _gaussian_filter(gray_ref * gray_test) - mu_xy

    numerator = (2.0 * mu_xy + c1) * (2.0 * sigma_xy + c2)
    denominator = (mu_x_sq + mu_y_sq + c1) * (sigma_x_sq + sigma_y_sq + c2)
    ssim_map = numerator / np.maximum(denominator, 1e-12)
    return float(ssim_map.mean())


def compare_pair(ref_path: Path, test_path: Path, heatmap_path: Path | None = None) -> dict:
    ref = load_rgb_float(ref_path)
    test = load_rgb_float(test_path)

    if ref.shape != test.shape:
        raise ValueError(
            f"Image size mismatch: {ref_path} has {ref.shape}, "
            f"{test_path} has {test.shape}"
        )

    diff = ref - test
    abs_diff = np.abs(diff)

    mae = float(abs_diff.mean())
    mse = float((diff ** 2).mean())
    rmse = float(np.sqrt(mse))
    max_abs_diff = float(abs_diff.max())
    identical = bool(np.all(abs_diff == 0.0))

    if identical or mse == 0.0:
        psnr_db = None
    else:
        psnr_db = float(20.0 * np.log10(255.0 / rmse))

    ssim = 1.0 if identical else compute_ssim(rgb_to_gray(ref), rgb_to_gray(test))

    if heatmap_path is not None:
        heatmap_path.parent.mkdir(parents=True, exist_ok=True)
        # Normalize absolute difference for visualization
        peak = float(abs_diff.max())
        if peak > 0.0:
            heat = np.clip(abs_diff / peak * 255.0, 0, 255).astype(np.uint8)
        else:
            heat = np.zeros_like(abs_diff, dtype=np.uint8)
        # Heatmap in grayscale is enough and avoids colormap dependencies
        heat_gray = heat.mean(axis=2).astype(np.uint8)
        Image.fromarray(heat_gray, mode="L").save(heatmap_path)

    return {
        "ref_file": ref_path.name,
        "test_file": test_path.name,
        "width": int(ref.shape[1]),
        "height": int(ref.shape[0]),
        "identical": identical,
        "mae": round(mae, 6),
        "rmse": round(rmse, 6),
        "max_abs_diff": round(max_abs_diff, 6),
        "psnr_db": None if psnr_db is None else round(psnr_db, 4),
        "ssim": round(ssim, 6),
        "heatmap_file": heatmap_path.name if heatmap_path else None,
    }


def list_images(directory: Path) -> list[Path]:
    return sorted(
        p for p in directory.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    )


def resolve_pairs(ref_arg: Path, test_arg: Path) -> list[tuple[Path, Path]]:
    if ref_arg.is_file() and test_arg.is_file():
        return [(ref_arg, test_arg)]

    if ref_arg.is_dir() and test_arg.is_dir():
        ref_imgs = list_images(ref_arg)
        test_imgs = list_images(test_arg)
        if not ref_imgs or not test_imgs:
            raise ValueError("One of the input directories contains no images")
        if len(ref_imgs) != len(test_imgs):
            raise ValueError(
                f"Directory image count mismatch: {len(ref_imgs)} vs {len(test_imgs)}"
            )
        return list(zip(ref_imgs, test_imgs))

    raise ValueError("Both --ref and --test must be files or both must be directories")


def make_synthetic_pair(base_dir: Path):
    base_dir.mkdir(parents=True, exist_ok=True)
    ref_dir = base_dir / "ref"
    test_dir = base_dir / "test"
    ref_dir.mkdir(parents=True, exist_ok=True)
    test_dir.mkdir(parents=True, exist_ok=True)

    rng = np.random.default_rng(42)
    h, w = 256, 256
    yy, xx = np.mgrid[0:h, 0:w]

    # Smooth background plus sharp structural blocks/circle so blur clearly
    # destroys structural similarity.
    smooth = 80.0 + 50.0 * (xx / w) + 35.0 * (yy / h)
    checker = (((xx // 32) + (yy // 32)) % 2) * 80.0
    circle = ((xx - 128) ** 2 + (yy - 128) ** 2 < 60 ** 2) * 70.0
    gray_base = smooth + checker + circle

    base = np.zeros((h, w, 3), dtype=np.float32)
    base[:, :, 0] = gray_base
    base[:, :, 1] = gray_base * 0.9 + 10.0
    base[:, :, 2] = 255.0 - gray_base * 0.8
    base += rng.normal(0, 4.0, size=(h, w, 3)).astype(np.float32)
    base = np.clip(base, 0, 255).astype(np.uint8)

    ref_img = Image.fromarray(base, mode="RGB")
    ref_path = ref_dir / "frame_00001.png"
    ref_img.save(ref_path)

    # Test 1: identical
    test_img = ref_img.copy()
    test_img.save(test_dir / "frame_00001.png")

    # Test 2: mild noise (should still have high PSNR/SSIM)
    mild = np.clip(
        base.astype(np.float32) + rng.normal(0, 8.0, size=base.shape),
        0, 255
    ).astype(np.uint8)
    Image.fromarray(mild, mode="RGB").save(test_dir / "frame_00002.png")
    ref_img.save(ref_dir / "frame_00002.png")

    # Test 3: heavy blur + darken (should have much lower PSNR/SSIM)
    heavy_img = ref_img.filter(ImageFilter.GaussianBlur(radius=5))
    heavy = np.asarray(heavy_img, dtype=np.float32) * 0.65
    heavy = np.clip(heavy, 0, 255).astype(np.uint8)
    Image.fromarray(heavy, mode="RGB").save(test_dir / "frame_00003.png")
    ref_img.save(ref_dir / "frame_00003.png")

    return ref_dir, test_dir


def run_self_test(base_dir: Path) -> None:
    ref_dir, test_dir = make_synthetic_pair(base_dir)
    pairs = resolve_pairs(ref_dir, test_dir)
    heat_dir = base_dir / "heatmaps"

    results = []
    for i, (ref_p, test_p) in enumerate(pairs):
        heat_path = heat_dir / f"diff_{i+1:05d}.png"
        results.append(compare_pair(ref_p, test_p, heatmap_path=heat_path))

    identical_res = results[0]
    mild_res = results[1]
    heavy_res = results[2]

    assert identical_res["identical"] is True
    assert identical_res["mae"] == 0.0
    assert identical_res["ssim"] == 1.0
    assert identical_res["psnr_db"] is None

    assert mild_res["ssim"] < identical_res["ssim"]
    assert mild_res["psnr_db"] is not None and mild_res["psnr_db"] > 20.0

    assert heavy_res["ssim"] < mild_res["ssim"]
    assert heavy_res["mae"] > mild_res["mae"]
    assert heavy_res["psnr_db"] < mild_res["psnr_db"]

    metrics_path = base_dir / "render_compare_metrics.json"
    report = {
        "self_test": True,
        "num_pairs": len(results),
        "results": results,
    }
    metrics_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"[self-test] compared {len(results)} synthetic pairs -> {base_dir}")
    print(f"[self-test] identical: mae=0.0 ssim=1.0 psnr=None")
    print(
        f"[self-test] mild: mae={mild_res['mae']} ssim={mild_res['ssim']} "
        f"psnr={mild_res['psnr_db']}"
    )
    print(
        f"[self-test] heavy: mae={heavy_res['mae']} ssim={heavy_res['ssim']} "
        f"psnr={heavy_res['psnr_db']}"
    )
    print(f"[self-test] metrics -> {metrics_path}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare reference and test rendered images (PSNR/SSIM/MAE)."
    )
    parser.add_argument("--ref", type=Path, help="Reference image or directory")
    parser.add_argument("--test", type=Path, help="Test image or directory")
    parser.add_argument(
        "--metrics-out",
        type=Path,
        default=None,
        help="Optional JSON output path",
    )
    parser.add_argument(
        "--heatmap-dir",
        type=Path,
        default=None,
        help="Optional directory to save absolute-difference heatmaps",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run synthetic comparison self-test",
    )
    args = parser.parse_args()

    if args.self_test:
        run_self_test(Path(__file__).resolve().parent / "_self_test")
        return

    if not args.ref or not args.test:
        parser.error("--ref and --test are required unless --self-test is used")

    pairs = resolve_pairs(args.ref, args.test)
    results = []
    for i, (ref_p, test_p) in enumerate(pairs):
        heat_path = (
            args.heatmap_dir / f"diff_{i+1:05d}.png"
            if args.heatmap_dir
            else None
        )
        results.append(compare_pair(ref_p, test_p, heatmap_path=heat_path))

    def mean_of(key: str):
        vals = [r[key] for r in results if r[key] is not None]
        return round(float(np.mean(vals)), 4) if vals else None

    report = {
        "num_pairs": len(results),
        "summary": {
            "mean_mae": mean_of("mae"),
            "mean_rmse": mean_of("rmse"),
            "mean_psnr_db": mean_of("psnr_db"),
            "mean_ssim": mean_of("ssim"),
        },
        "results": results,
    }

    if args.metrics_out:
        args.metrics_out.parent.mkdir(parents=True, exist_ok=True)
        args.metrics_out.write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(f"[compare] metrics -> {args.metrics_out}")

    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()