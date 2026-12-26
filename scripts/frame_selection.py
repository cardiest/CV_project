"""Motion budgets and constrained keyframe placement shared by the worker and pilots."""

import math

import cv2
import numpy as np

FPS = 6
SIZE = 320
MAX_VIEWS = 80
MAX_DENSITY_GAP = FPS // 2  # One input in every three consecutive 6 fps slots.


CANDIDATE_FILTER = f"fps={FPS},crop='min(iw,ih)':'min(iw,ih)',scale={SIZE}:{SIZE}:flags=area"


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


def motion_weights(adjacent):
    o, _, d, _, n = np.asarray(adjacent).T
    motion = np.where((o < 0.35) | (n < 30), 40 * 2 / FPS, np.minimum(d, 64))
    # Split motion at a boundary equally between its two candidates.
    return (np.r_[0, motion] + np.r_[motion, 0]) / 2


def allocate_motion(weights, space, remaining):
    """Distribute a fractional budget, redistributing excess from full bins."""
    if remaining < -1e-9 or remaining > space.sum() + 1e-9:
        raise ValueError("Motion budget exceeds capacity")
    space = space.copy()
    allocation = np.zeros(len(weights))
    while remaining > 1e-9:
        w = np.where(space > 0, weights, 0)
        if w.sum() == 0:
            w = space
        share = remaining * w / w.sum()
        full = (space > 0) & (share >= space)
        if not full.any():
            return allocation + share
        allocation[full] = space[full]
        remaining -= space[full].sum()
        space[full] = 0
    return allocation


def density_quotas(adjacent, count):
    """Reserve 2 fps, then round the proportional extras by largest remainder."""
    size = len(adjacent) + 1
    starts = np.arange(0, size, FPS)
    capacity = np.diff(np.r_[starts, size])
    quota = (capacity + MAX_DENSITY_GAP - 1) // MAX_DENSITY_GAP
    if not max(2, quota.sum()) <= count <= min(size, MAX_VIEWS):
        raise ValueError("View count incompatible with the 2 fps minimum or input cap")
    weights = np.add.reduceat(motion_weights(adjacent), starts)
    extras = allocate_motion(weights, capacity - quota, count - quota.sum())
    quota += np.floor(extras).astype(int)
    order = np.argsort(-(extras % 1), kind="stable")
    quota[order[: count - quota.sum()]] += 1
    return quota


def density_bounds(adjacent, count, continuous=False):
    """Return inclusive candidate bounds for each input rank in the ordered path."""
    size = len(adjacent) + 1
    if not continuous:
        quotas = density_quotas(adjacent, count)
        starts = np.repeat(np.arange(len(quotas)) * FPS, quotas)
        return starts, np.minimum(starts + FPS, size) - 1
    minimum = 1 / MAX_DENSITY_GAP
    extras = allocate_motion(
        motion_weights(adjacent), np.full(size, 1 - minimum), count - size * minimum
    )
    cumulative = np.cumsum(minimum + extras)
    # After every candidate the selected count must be the floor or ceil of demand.
    ranks = np.arange(count)
    return (
        np.searchsorted(cumulative, ranks + 1e-9),
        np.searchsorted(cumulative, ranks + 1 - 1e-9),
    )


def path(q, features, count, progress=None, bounds=None):
    """K4 reward with optional hybrid spacing and hard coverage constraints."""
    size = len(q)
    if not 2 <= count <= min(size, MAX_VIEWS):
        raise ValueError("Invalid view count")
    scores = np.full((count, size), -np.inf)
    prev = np.zeros_like(scores, dtype=int)
    gap_limit = FPS if bounds is None else MAX_DENSITY_GAP
    first_end = 3 if bounds is None else min(3, bounds[1][0] + 1)
    scores[0, :first_end] = 0.35 * q[:first_end]
    rewards = {ij: edge(*z) for ij, z in features.items()}
    if progress is not None:
        for i, j in rewards:
            gap = (progress[j] - progress[i]) * (count - 1)
            rewards[i, j] -= 0.35 * (gap - 1) ** 2
    for k in range(1, count):
        start, end = (0, size) if bounds is None else (bounds[0][k], bounds[1][k] + 1)
        for j in range(max(k, start), end):
            value, prev[k, j] = max(
                (scores[k - 1, i] + rewards[i, j], i) for i in range(max(0, j - gap_limit), j)
            )
            scores[k, j] = value + 0.35 * q[j]
    if not np.isfinite(scores[-1, -3:]).any():
        raise ValueError("No path spans the candidate pool with this gap limit")
    ids = [int(scores[-1, -3:].argmax()) + max(0, size - 3)]
    for k in range(count - 1, 0, -1):
        ids.append(int(prev[k, ids[-1]]))
    return ids[::-1]


def score_candidates(images, gap_limit=FPS):
    images = np.asarray(images)
    size = len(images)
    q = quality(images)
    corners = [cv2.goodFeaturesToTrack(x, 350, 0.01, 7) for x in images]
    features = {
        (i, j): pair(images[i], images[j], corners[i])
        for i in range(size)
        for j in range(i + 1, min(size, i + gap_limit + 1))
    }
    adjacent = [features[i, i + 1] for i in range(size - 1)]
    progress, budget, fallback = activity(adjacent)
    timeline = np.linspace(0, 1, size)
    mixed = (timeline + progress) / 2
    return q, features, adjacent, progress, mixed, budget, fallback


def adaptive_frames(images, *, policy="per_second", count=None, limit=MAX_VIEWS):
    """Select sorted indices from 6 fps candidates, reporting any uniform fallback."""
    if policy not in ("hybrid", "per_second", "continuous", "floor"):
        raise ValueError("Unknown placement policy")
    density = policy != "hybrid"
    size = len(images)
    if size < 2:
        raise ValueError("At least two candidates are required")
    if not 2 <= limit <= MAX_VIEWS:
        raise ValueError("Invalid input limit")
    if count is not None and not 2 <= count <= min(size, limit):
        raise ValueError("Invalid view count")
    minimum = math.ceil(size / MAX_DENSITY_GAP)
    capacity = limit if count is None else count
    if density and minimum > capacity:
        return np.linspace(0, size - 1, capacity).round().astype(int).tolist(), "density_infeasible"
    q, features, adjacent, _, mixed, budget, fallback = score_candidates(
        images, MAX_DENSITY_GAP if density else FPS
    )
    if count is None:
        count = min(limit, max(minimum, budget) if density else budget)
    if fallback:
        if density:
            ids = ((np.arange(count) + 0.5) * size / count).astype(int)
        else:
            ids = np.linspace(0, size - 1, count).round().astype(int)
        return ids.tolist(), "weak_tracking"
    bounds = None
    if policy == "floor":
        # Isolate the gap limit from changes to the allocation of extra inputs.
        ranks = np.arange(count)
        bounds = ranks, size - count + ranks
    elif density:
        bounds = density_bounds(adjacent, count, continuous=policy == "continuous")
    return path(q, features, count, mixed, bounds), None
