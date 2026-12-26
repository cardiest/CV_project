"""Offline placement and count experiment on the recorded video splits.

Print a replayable selection manifest. Only the 6 fps candidates enter scoring.
"""

import argparse
import hashlib
import json
import math
import subprocess
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
FPS = 6
SIZE = 320
MAX_VIEWS = 80


def candidates(video):
    crop = "crop='min(iw,ih)':'min(iw,ih)'"
    raw = subprocess.check_output(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-nostdin",
            "-loglevel",
            "error",
            "-i",
            str(video),
            "-vf",
            f"fps={FPS},{crop},scale={SIZE}:{SIZE}:flags=area",
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    return np.frombuffer(raw, dtype=np.uint8).reshape(-1, SIZE, SIZE)


def quality(images):
    lap = np.array([cv2.Laplacian(x, cv2.CV_32F).var() for x in images])
    median = np.array([np.median(lap[max(0, i - 3) : i + 4]) for i in range(len(images))])
    exposure = ((images < 7) | (images > 248)).mean(axis=(1, 2))
    return np.clip(0.5 + 0.7 * np.log((lap + 1) / (median + 1)), 0, 1) - np.minimum(0.4, exposure)


def pair(a, b, points):
    if points is None or len(points) < 15:
        return 0, 0, 0, 0, 0
    params = dict(
        winSize=(21, 21),
        maxLevel=3,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.03),
    )
    ends, forward, _ = cv2.calcOpticalFlowPyrLK(a, b, points, None, **params)
    back, reverse, _ = cv2.calcOpticalFlowPyrLK(b, a, ends, None, **params)
    valid = (
        (forward[:, 0] == 1)
        & (reverse[:, 0] == 1)
        & (np.linalg.norm((back - points)[:, 0], axis=1) < 1.5)
        & (ends.min((1, 2)) >= 0)
        & (ends.max((1, 2)) < SIZE)
    )
    x, y = points[valid, 0], ends[valid, 0]
    retention = len(x) / len(points)
    if len(x) < 4:
        return retention, 0, 0, 0, len(x)
    grid = len(np.unique(np.floor(x / (SIZE / 4)), axis=0)) / 16
    motion = float(np.median(np.linalg.norm(x - y, axis=1)))
    h, inliers = cv2.findHomography(x, y, cv2.RANSAC, 2.5, maxIters=400, confidence=0.99)
    residual = 0
    if h is not None and inliers.sum() >= 12:
        projected = cv2.perspectiveTransform(x[:, None], h)[:, 0]
        residual = float(np.median(np.linalg.norm(projected - y, axis=1)))
    return retention, grid, motion, residual, len(x)


def edge(o, g, d, r, n):
    return (
        0.35 * o
        + 0.15 * g
        + 0.25 * min(d / 32, 1)
        + 0.1 * min(r / 2, 1)
        - 0.25 * max(0, (d - 64) / 64)
        - 1.2 * max(0, 1 - o / 0.35)
        - 1.2 * max(0, 1 - n / 30)
    )


def activity(adjacent):
    """Use 1 Hz for static content and 2 Hz when adjacent tracking fails."""
    if len(adjacent) == 0:
        raise ValueError("At least two candidates are required")
    o, _, d, _, n = np.asarray(adjacent).T
    weak = (o < 0.35) | (n < 30)
    weights = np.where(weak, 2 / FPS, np.maximum(1 / FPS, np.minimum(d, 64) / 40))
    progress = np.r_[0, weights.cumsum()]
    size = len(progress)
    fallback = bool(weak.mean() > 0.5)
    count = round(2 * size / FPS) if fallback else 1 + math.ceil(math.fsum(weights))
    return progress / progress[-1], min(size, MAX_VIEWS, max(2, count)), fallback


def path(q, features, count, progress=None):
    """K4 without a progress curve, K9 with a squared spacing penalty."""
    size = len(q)
    if not 2 <= count <= min(size, MAX_VIEWS):
        raise ValueError("Invalid view count")
    scores = np.full((count, size), -np.inf)
    prev = np.zeros_like(scores, dtype=int)
    scores[0, :3] = 0.35 * q[:3]
    rewards = {ij: edge(*z) for ij, z in features.items()}
    if progress is not None:
        for i, j in rewards:
            gap = (progress[j] - progress[i]) * (count - 1)
            rewards[i, j] -= 0.35 * (gap - 1) ** 2
    for k in range(1, count):
        for j in range(k, size):
            value, prev[k, j] = max(
                (scores[k - 1, i] + rewards[i, j], i) for i in range(max(0, j - FPS), j)
            )
            scores[k, j] = value + 0.35 * q[j]
    if not np.isfinite(scores[-1, -3:]).any():
        raise ValueError("No path spans the candidate pool with this gap limit")
    ids = [int(scores[-1, -3:].argmax()) + size - 3]
    for k in range(count - 1, 0, -1):
        ids.append(int(prev[k, ids[-1]]))
    return ids[::-1]


def spaced(progress, count):
    """Nearest feasible quantiles, reserving enough distinct frames for later targets."""
    ids = []
    for k, target in enumerate(np.linspace(0, 1, count)):
        lo = ids[-1] + 1 if ids else 0
        hi = len(progress) - count + k + 1
        ids.append(lo + int(np.argmin(abs(progress[lo:hi] - target))))
    return ids


def tracking_count(q, features):
    """K5a: find the smallest K with acceptable tracking and redundancy on K4."""
    # Either endpoint may be two candidates in from the boundary.
    first = max(2, 1 + math.ceil((len(q) - 5) / FPS))
    for count in range(first, min(len(q), MAX_VIEWS) + 1):
        ids = path(q, features, count)
        pairs = [features[i, j] for i, j in zip(ids, ids[1:])]
        o, _, d, r, n = np.asarray(pairs).T
        weak = (o < 0.35) | (n < 30)
        redundant = ~weak & (d < 8) & (r < 0.5)
        if weak.mean() <= 0.05 and redundant.mean() <= 0.10:
            return count
    raise ValueError("No recorded K5a control meets both tracking thresholds")


def select(video, split):
    cv2.setNumThreads(4)
    cv2.setRNGSeed(42)
    images = candidates(video)
    size = len(images)
    indoor = "candidate_source" in split
    source = split["candidate_source"] if indoor else split["variants"]["a94"]["input"]
    if size != len(source):
        raise ValueError("Candidate pool differs from the recorded split")
    if set(source).intersection(i for i, _ in split["test_source_and_seconds"]):
        raise ValueError("Candidate pool overlaps evaluation frames")
    q = quality(images)
    corners = [cv2.goodFeaturesToTrack(x, 350, 0.01, 7) for x in images]
    features = {
        (i, j): pair(images[i], images[j], corners[i])
        for i in range(size)
        for j in range(i + 1, min(size, i + FPS + 1))
    }
    progress, budget, fallback = activity([features[i, i + 1] for i in range(size - 1)])
    timeline = np.linspace(0, 1, size)
    mixed = (timeline + progress) / 2
    variants = {}

    def add(tag, ids):
        raw = [source[i] for i in ids]
        if len(raw) != int(tag[1:]) or len(raw) > MAX_VIEWS or raw != sorted(set(raw)):
            raise ValueError(f"Invalid selection for {tag}")
        recorded = split["variants"].get(tag)
        if recorded is not None and recorded["input"] != raw:
            raise ValueError(f"Selection disagrees with the recorded {tag} control")
        # The classroom report lists only additions to its earlier frame sweep.
        if indoor or recorded is None:
            variants[tag] = {"input": raw}

    original = tracking_count(q, features)
    counts = {original, 39, 48, budget}
    if indoor:
        baseline = split["baseline_source"]
        add(f"b{len(baseline)}", [source.index(i) for i in baseline])
        counts.update([len(baseline), 64])
        # All placements coincide at the size of the candidate pool.
        add(f"u{size}", range(size))
    else:
        counts.update([46, MAX_VIEWS])
    for k in sorted(counts):
        add(f"u{k}", np.linspace(0, size - 1, k).round().astype(int))
        add(f"a{k}", path(q, features, k))
        add(f"h{k}", path(q, features, k, mixed))
    add("q48", [block[q[block].argmax()] for block in np.array_split(np.arange(size), 48)])
    add("m48", spaced(progress, 48))
    return dict(
        video_sha256=split["video_sha256"],
        max_views=MAX_VIEWS,
        tracking_count=original,
        selected_count=budget,
        selected_variant=f"u{budget}" if fallback else f"h{budget}",
        fallback=fallback,
        variants=variants,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    args = parser.parse_args()
    digest = hashlib.sha256(args.video.read_bytes()).hexdigest()
    for name in ("frame-sweep.json", "indoor-pilot.json"):
        split = json.loads((ROOT / "results" / name).read_text(encoding="utf8"))
        if digest == split["video_sha256"]:
            print(json.dumps(select(args.video, split)))
            return
    parser.error("Use a video matching a recorded split.")


if __name__ == "__main__":
    main()
