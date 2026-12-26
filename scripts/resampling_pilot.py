"""Offline experiment: compensate retained splats before the shared merges."""

import argparse
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from plyfile import PlyData


def inclusion_probabilities(alpha, weight, budget):
    """Find p = clip(c * alpha * weight, alpha, 1) with sum(p) = budget."""
    alpha = np.asarray(alpha, dtype=np.float64)
    if not 0 < budget < len(alpha) or alpha.sum() >= budget:
        raise ValueError("The requested budget cannot preserve opacity with these bounds")
    score = alpha * weight
    if not np.isfinite(score).all() or (score <= 0).any():
        raise ValueError("Invalid sampling weight")
    lo, hi = 0.0, 1.0
    probs = np.empty_like(score)

    def total(c):
        np.multiply(score, c, out=probs)
        np.clip(probs, alpha, 1.0, out=probs)
        return probs.sum()

    while total(hi) < budget:
        hi *= 2
    for _ in range(48):
        mid = (lo + hi) / 2
        size = total(mid)
        if abs(size - budget) < 1e-7:
            return probs
        if size < budget:
            lo = mid
        else:
            hi = mid
    raise ValueError("Sampling budget did not converge")


def projected_weight(v, pose_file):
    """Favor potentially large footprints in eight training cameras, without test views."""
    import torch

    poses = torch.load(pose_file, map_location="cpu", weights_only=True)
    cameras = poses["extrinsic"][0].numpy()
    intrinsics = poses["intrinsic"][0].numpy()
    x, y, z = [np.ascontiguousarray(v[k]) for k in ("x", "y", "z")]
    peak = np.zeros(len(v), np.float32)
    for i in np.linspace(0, len(cameras) - 1, min(8, len(cameras))).round().astype(int):
        pose = cameras[i]
        k = intrinsics[i]

        def coord(j):
            axis = pose[:3, j]
            return x * axis[0] + y * axis[1] + z * axis[2] - axis @ pose[:3, 3]

        depth = coord(2)
        visible = depth > 1e-5
        for j in range(2):
            pos = coord(j) * k[j, j] + depth * k[j, 2]
            visible &= (pos >= 0) & (pos <= depth)
        scale = 448 * np.sqrt(k[0, 0] * k[1, 1])
        np.maximum(peak, scale / np.maximum(depth, 1e-5), out=peak, where=visible)

    # Use the two longest axes so a small thickness does not erase a thin surface.
    a, b, c = (v[f"scale_{i}"] for i in range(3))
    radius = np.exp(0.5 * (a + b + c - np.minimum(np.minimum(a, b), c)))
    return np.minimum(4.0, np.hypot(1.0, peak * radius))


def systematic_mask(probs, offset):
    # One random offset gives systematic sampling in source order. Each splat's
    # marginal inclusion probability is p, but neighboring selections are correlated.
    ranks = np.floor(np.cumsum(probs) + offset)
    return np.diff(ranks, prepend=0) > 0


def resample(source, destination, budget, projected, seed):
    data = PlyData.read(source / "canonical.ply")
    v = data["vertex"].data
    alpha = 1 / (1 + np.exp(-v["opacity"].astype(np.float64)))
    weight = projected_weight(v, source / "classroom_poses.pt") if projected else 1.0
    probs = inclusion_probabilities(alpha, weight, budget)
    keep = systematic_mask(probs, np.random.default_rng(seed).random())
    if keep.sum() != budget:
        raise ValueError("Unexpected sample count")
    rows = v[keep]
    adjusted = np.clip(alpha[keep] / probs[keep], 1e-6, 1 - 1e-6)
    rows["opacity"] = np.log(adjusted) - np.log1p(-adjusted)
    data["vertex"].data = rows
    data.write(destination)
    return dict(
        inputs=len(alpha),
        kept=budget,
        seed=seed,
        projected=projected,
        original_alpha_sum=float(alpha.sum()),
        retained_alpha_sum=float(adjusted.sum()),
        dropped_over_01=int(((alpha > 0.1) & ~keep).sum()),
    )


def main():
    import packing_pilot as pilot

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Frozen adaptive quality pilot folder")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--budget", type=int, help="Fixed count, optional for --adaptive")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--projected", action="store_true")
    modes.add_argument("--adaptive", action="store_true", help="Protect local opacity and edges")
    modes.add_argument("--adaptive-radius", action="store_true", help="Use radius instead of area")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--evaluate", type=Path, metavar="VIDEO")
    args = parser.parse_args()
    source = args.source.resolve()
    if args.adaptive or args.adaptive_radius:
        mode = "adaptive" if args.adaptive else "adaptive-radius"
        if args.budget is not None:
            mode += f"-{args.budget}"
    else:
        if args.budget is None:
            parser.error("--budget is required without --adaptive")
        mode = f"projected-{args.budget}" if args.projected else f"alpha-{args.budget}"
    folder = args.out.resolve() / f"{mode}-{args.seed}" / source.parent.name
    if args.evaluate:
        with TemporaryDirectory() as temp:
            pilot.evaluate(source, [folder], args.evaluate.resolve(), Path(temp))
        return
    folder.parent.mkdir(parents=True, exist_ok=True)
    if folder.exists():
        parser.error("Choose a fresh output directory")
    with TemporaryDirectory(dir=folder.parent) as temp:
        ply = Path(temp) / "resampled.ply"
        start = time.perf_counter()
        if args.adaptive or args.adaptive_radius:
            import adaptive_pruning

            sampling = adaptive_pruning.resample(
                source,
                ply,
                args.budget,
                args.seed,
                max(pilot.q.BUDGETS.values()),
                area=args.adaptive,
            )
        else:
            sampling = resample(source, ply, args.budget, args.projected, args.seed)
        elapsed = time.perf_counter() - start
        stats = pilot.pack(ply, folder, "shared")
        stats["stage"] = {"resample": elapsed, **stats["stage"]}
        stats["sampling"] = sampling
        (folder / "times.json").write_text(json.dumps(stats, indent=2), encoding="utf8")
        print(folder, stats["stage"], sampling, flush=True)


if __name__ == "__main__":
    main()
