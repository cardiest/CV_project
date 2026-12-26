"""Pre-merge thinning using only reconstruction cameras and their input photos."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
import torch
from PIL import Image
from plyfile import PlyData

SIZE = 448
TILE = 4
VIEWS = 8
MAX_ROWS = 1 << 22  # At most one multi-block merge on this packing route.
TARGET = 0.22  # Nominal compensated alpha for a unit-weight, flat-region splat.


def edge_map(path):
    # Match AnySplat's shorter-side resize and center crop before projecting.
    with Image.open(path) as image:
        w, h = image.size
        scale = SIZE / min(w, h)
        width, height = (int(w * scale), SIZE) if w > h else (SIZE, int(h * scale))
        left, top = (width - SIZE) // 2, (height - SIZE) // 2
        image = image.convert("RGB").resize((width, height))
        patch = image.crop((left, top, left + SIZE, top + SIZE))
        gray = np.asarray(patch.convert("L"), dtype=np.float32) / 255
    gray = cv2.GaussianBlur(gray, (5, 5), 1)
    dx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
    dy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    # OpenCV's optimized magnitude can round differently with buffer alignment.
    # Even a one-ULP change can shift a systematic sample across a boundary.
    gradient = np.sqrt(dx * dx + dy * dy)
    # Allow one pixel of registration error. Ignore weak sensor noise.
    return np.clip((cv2.dilate(gradient, np.ones((3, 3), np.uint8)) - 0.08) / 0.52, 0, 1)


def project(vertices, source, device, frames=None):
    """Assign each center to its highest-resolution in-frame camera and a 4x4 tile."""
    poses = torch.load(source / "classroom_poses.pt", map_location="cpu", weights_only=True)
    cameras = poses["extrinsic"][0].numpy()
    intrinsics = poses["intrinsic"][0].numpy()
    if frames is None:
        # Frozen pilots retain the source frame numbers from their split.
        frames = source / "inputs"
        manifest = json.loads((source.parent / "inputs.json").read_text(encoding="utf8"))
        ids = manifest["inputs"][source.name]
    else:
        # The worker feeds all selected JPEGs to inference in FFmpeg output order.
        ids = range(1, len(cameras) + 1)
    images = sorted(frames.glob("*.jpg"))
    if not cameras.size or len(cameras) != len(intrinsics) or len(images) != len(cameras):
        raise ValueError("Expected one input image per camera")
    if images != [frames / f"{i:05d}.jpg" for i in ids]:
        raise ValueError("Image order differs from reconstruction inputs")
    if (
        not np.isfinite(cameras).all()
        or not np.isfinite(intrinsics).all()
        or (intrinsics[:, (0, 1), (0, 1)] <= 0).any()
    ):
        raise ValueError("Invalid projection camera")

    def field(name):
        return torch.from_numpy(np.ascontiguousarray(vertices[name])).to(device)

    x, y, z = (field(k) for k in ("x", "y", "z"))
    peak = torch.zeros_like(x)
    edge = torch.zeros_like(x)
    tile = torch.zeros_like(x, dtype=torch.int32)  # 0 is outside all sampled views.
    pixel = torch.zeros_like(tile)
    side = SIZE // TILE
    indices = np.linspace(0, len(images) - 1, min(VIEWS, len(images))).round().astype(int)
    for view, i in enumerate(indices):
        pose, k = cameras[i], intrinsics[i]

        def coord(j):
            axis = pose[:3, j]
            return x * axis[0] + y * axis[1] + z * axis[2] - axis @ pose[:3, 3]

        depth = coord(2)
        inv = SIZE / depth.clamp_min(1e-5)
        u = coord(0) * k[0, 0] * inv + SIZE * k[0, 2]
        v = coord(1) * k[1, 1] * inv + SIZE * k[1, 2]
        resolution = np.sqrt(k[0, 0] * k[1, 1]) * inv
        use = (resolution > peak) & (depth > 1e-5) & (u >= 0) & (v >= 0) & (u < SIZE) & (v < SIZE)
        col, row = u.int().clamp_(0, SIZE - 1), v.int().clamp_(0, SIZE - 1)
        edges = torch.from_numpy(edge_map(images[i])).to(device)
        edge = torch.where(use, edges[row, col], edge)
        peak = torch.where(use, resolution, peak)
        group = (view * side + row // TILE) * side + col // TILE + 1
        tile = torch.where(use, group, tile)
        pixel = torch.where(use, (row % TILE) * TILE + col % TILE, pixel)

    a, b, c = (field(f"scale_{i}") for i in range(3))
    radius = ((a + b + c - a.minimum(b).minimum(c)) * 0.5).exp()
    weight = (1 + (peak * radius).square()).sqrt().clamp_max(4)
    return weight, edge, tile, pixel


def adaptive_count(demand, required, size, minimum):
    """Round up near a complete merge generation so both profiles can reuse it."""
    if minimum <= 0:
        raise ValueError("Expected a positive final profile size")
    budget = max(required, min(MAX_ROWS, demand, size))
    boundary = minimum
    while boundary < budget:
        boundary *= 2
    if boundary <= min(MAX_ROWS, size) and 0.95 * boundary <= budget:
        return boundary
    return budget


def probabilities(alpha, weight, edge, tile, minimum, budget=None, *, area=True):
    """Protect one representative per observed tile, then solve the remaining budget."""
    alpha = alpha.double()
    score = alpha * weight * (1 + 0.65 * edge)
    if not len(score) or not torch.isfinite(score).all() or (score <= 0).any() or (alpha > 1).any():
        raise ValueError("Invalid opacity or importance")
    size = len(alpha)
    groups = int(tile.max()) + 1
    ids = torch.arange(size, device=tile.device)
    index = tile.long()
    best = score.new_zeros(groups).scatter_reduce_(0, index, score, "amax")
    # Break ties by original row. Offscreen splats have no shared spatial cell.
    winners = torch.where(score == best[index], ids, size)
    first = ids.new_full((groups,), size).scatter_reduce_(0, index, winners, "amin")
    protected = (tile > 0) & (first[index] == ids)
    floor = torch.where(protected, 1.0, alpha)
    demand = int(torch.ceil((score / TARGET).clamp_max(1).maximum(floor).sum()))
    required = min(size, max(minimum, int(torch.ceil(floor.sum()))))
    if budget is None:
        budget = adaptive_count(demand, required, size, minimum)
    if not required <= budget <= size:
        raise ValueError("Budget conflicts with opacity, tile coverage or profile size")
    info = dict(demand=demand, protected=int(protected.sum()), kept=budget)
    if budget == size:
        return torch.ones_like(alpha), info
    if budget == float(floor.sum()):
        return floor, info

    # Estimate demand using the radius so a few large projections cannot
    # dominate the count. Allocate the remaining slots using projected area.
    if area:
        score = score * weight
    lo, hi = 0.0, 1.0

    def scaled(c):
        return (score * c).clamp_max(1).maximum(floor)

    while scaled(hi).sum() < budget:
        hi *= 2
    for _ in range(52):
        mid = (lo + hi) / 2
        probs = scaled(mid)
        total = float(probs.sum())
        if abs(total - budget) < 1e-7:
            return probs, info
        if total < budget:
            lo = mid
        else:
            hi = mid
    raise ValueError("Sampling budget did not converge")


def select(probs, tile, pixel, seed):
    """One systematic sample in camera, tile, pixel, source-row order."""
    order = torch.argsort(tile * TILE**2 + pixel, stable=True)
    offset = np.random.default_rng(seed).random()
    ranks = (probs[order].cumsum(0) + offset).floor()
    hits = torch.diff(ranks, prepend=ranks.new_zeros(1)) > 0
    keep = torch.empty_like(hits)
    keep[order] = hits
    return keep


def compensate(alpha, probs, keep, tile):
    """Correct residual tile errors without reducing any original retained alpha."""
    retained = alpha[keep]
    adjusted = retained / probs[keep]
    groups = int(tile.max()) + 1
    index = tile[keep].long()

    def sums(values, ids=index):
        # Fixed point makes the result independent of CUDA atomic addition order.
        # Each term is in [0, 1]. Even 80 * 448**2 unit terms fit in int64.
        scale = 1 << 36
        units = (values * scale).round().long()
        return units.new_zeros(groups).scatter_add_(0, ids, units).double() / scale

    target = sums(alpha, tile.long())
    diff = target - sums(adjusted)
    diff[0] = 0  # Never pool unrelated offscreen rows.
    # Remove excess only from the compensation. Spread a deficit in proportion
    # to available headroom, limiting each increase to 25% to avoid bright specks.
    capacity = torch.where(
        diff[index] > 0, (1 - adjusted).minimum(0.25 * adjusted), adjusted - retained
    )
    fraction = (diff / sums(capacity).clamp_min(1e-12)).clamp(-1, 1)
    corrected = adjusted + capacity * fraction[index]
    mass = target[1:].sum().clamp_min(1e-12)
    return corrected, dict(
        relative_tile_error_before=float(diff[1:].abs().sum() / mass),
        relative_tile_error_after=float((target - sums(corrected))[1:].abs().sum() / mass),
    )


def resample(source, destination, budget, seed, minimum, *, area=True, frames=None):
    """Write the prefiltered canonical PLY. The final SOG counts stay unchanged."""
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    data = PlyData.read(source / "canonical.ply")
    vertices = data["vertex"].data
    alpha = torch.from_numpy(vertices["opacity"].copy()).to(device, torch.float64).sigmoid()
    weight, edge, tile, pixel = project(vertices, source, device, frames)
    probs, info = probabilities(alpha, weight, edge, tile, minimum, budget, area=area)
    keep = select(probs, tile, pixel, seed)
    if int(keep.sum()) != info["kept"]:
        raise ValueError("Unexpected sample count")
    corrected, errors = compensate(alpha, probs, keep, tile)
    rows = vertices[keep.cpu().numpy()]
    if info["kept"] < len(alpha):
        rows["opacity"] = corrected.logit(eps=1e-6).float().cpu().numpy()
    data["vertex"].data = rows
    data.write(destination)
    strong = edge >= 0.5
    return dict(
        inputs=len(alpha),
        seed=seed,
        device=str(device),
        area=area,
        **info,
        **errors,
        original_alpha_sum=float(alpha.sum()),
        retained_alpha_sum=float(corrected.sum()),
        edge_inputs=int(strong.sum()),
        edge_kept=int((strong & keep).sum()),
        offscreen=int((tile == 0).sum()),
    )


def main():
    """Run in a short-lived worker subprocess to release CUDA memory before merging."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--minimum", type=int, required=True)
    args = parser.parse_args()
    work = args.work
    stats = resample(
        work,
        work / "pruned.ply",
        budget=None,
        seed=42,
        minimum=args.minimum,
        frames=work / "frames",
    )
    (work / "pruning.json").write_text(json.dumps(stats, allow_nan=False), encoding="utf8")


if __name__ == "__main__":
    main()
