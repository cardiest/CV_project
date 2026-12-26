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

if __package__:
    from . import frame_selection as fs
else:
    import frame_selection as fs

ROOT = Path(__file__).resolve().parents[1]


def candidates(video):
    raw = subprocess.check_output(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-nostdin",
            "-loglevel",
            "error",
            "-i",
            str(video),
            "-vf",
            fs.CANDIDATE_FILTER,
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    return np.frombuffer(raw, dtype=np.uint8).reshape(-1, fs.SIZE, fs.SIZE)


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
    first = max(2, 1 + math.ceil((len(q) - 5) / fs.FPS))
    for count in range(first, min(len(q), fs.MAX_VIEWS) + 1):
        ids = fs.path(q, features, count)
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
    q, features, _, progress, mixed, budget, fallback = fs.score_candidates(images)
    variants = {}

    def add(tag, ids):
        raw = [source[i] for i in ids]
        if len(raw) != int(tag[1:]) or len(raw) > fs.MAX_VIEWS or raw != sorted(set(raw)):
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
        counts.update([46, fs.MAX_VIEWS])
    for k in sorted(counts):
        add(f"u{k}", np.linspace(0, size - 1, k).round().astype(int))
        add(f"a{k}", fs.path(q, features, k))
        add(f"h{k}", fs.path(q, features, k, mixed))
    add("q48", [block[q[block].argmax()] for block in np.array_split(np.arange(size), 48)])
    add("m48", spaced(progress, 48))
    return dict(
        video_sha256=split["video_sha256"],
        max_views=fs.MAX_VIEWS,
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
