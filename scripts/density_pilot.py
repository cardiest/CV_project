"""Compare hybrid placement with a 2 fps floor and motion-weighted extra views."""

import argparse
import hashlib
import json
import time
from pathlib import Path

import cv2
import numpy as np

from replay_frame_sweep import load_split, replay
from frame_selection import FPS, MAX_DENSITY_GAP, adaptive_frames
from selection_pilot import candidates


POLICIES = {"h": "hybrid", "d": "per_second", "c": "continuous", "f": "floor"}


def prepare(video, data, alternative="d"):
    cv2.setNumThreads(4)
    images = candidates(video)
    source = data.get("candidate_source") or data["variants"]["a94"]["input"]
    tests = [i for i, _ in data["test_source_and_seconds"]]
    if len(source) != len(images) or set(source).intersection(tests):
        raise ValueError("Invalid candidate pool or overlap with test frames")
    measurements = {}

    def measure(policy, count=None, timed=False):
        cv2.setRNGSeed(42)
        start = time.perf_counter()
        ids, fallback = adaptive_frames(images, policy=POLICIES[policy], count=count)
        elapsed = time.perf_counter() - start
        tag = f"{policy}{len(ids)}"
        raw = [source[i] for i in ids]
        if fallback or raw != sorted(set(raw)) or not raw[0] < tests[0] < tests[-1] < raw[-1]:
            raise ValueError(f"Invalid selection or unexpected fallback for {tag}")
        if policy == "h" and raw != data["variants"][tag]["input"]:
            raise ValueError(f"Baseline differs from the recorded selection for {tag}")
        slots = np.diff([-1, *ids, len(source)])
        if policy != "h" and slots.max() > MAX_DENSITY_GAP:
            raise ValueError("Missing coverage in a half-second window")
        row = measurements.setdefault(
            tag,
            dict(
                input=raw,
                per_second=np.bincount(
                    np.array(ids) // FPS, minlength=(len(source) + FPS - 1) // FPS
                ).tolist(),
                selection_ms=[],
            ),
        )
        if raw != row["input"]:
            raise ValueError(f"Unstable selection for {tag}")
        if timed:
            row["selection_ms"].append(round(elapsed * 1000, 3))
        return tag

    policies = ("h", alternative)
    baseline, candidate = map(measure, policies)
    if baseline[1:] != candidate[1:]:
        raise ValueError("This comparison requires matched automatic counts")
    forward = (baseline, candidate)
    reverse = forward[::-1]
    pairs = (forward, reverse, reverse, forward)
    for pair in pairs:
        for tag in pair:
            if measure(tag[0], timed=True) != tag:
                raise ValueError("Automatic budget changed during timing")
    fixed = [measure(policy, count=48) for policy in policies]
    # Use the fixed comparisons first, then counterbalance automatic runs.
    order = {tag: tag for tag in fixed}
    for i, pair in enumerate(pairs, 1):
        for tag in pair:
            order[f"{tag}-{i}"] = tag
    return dict(video_sha256=data["video_sha256"], variants=measurements, runs=order)


def summarize(folder):
    """Keep first-pass image scores and all timing samples, checking repeated renders."""
    study = json.loads((folder / "selection.json").read_text(encoding="utf8"))
    for tag, row in study["variants"].items():
        trials = []
        for name, policy in study["runs"].items():
            if policy != tag:
                continue
            stats = json.loads((folder / name / "scores.json").read_text(encoding="utf8"))
            scores = np.asarray(stats["per_view_psnr_ssim"])
            if not np.isfinite(scores).all():
                raise ValueError(f"Nonfinite scores for {name}")
            if not trials:
                first = scores
                row["gaussians"] = stats["gaussians"]
                row["psnr"] = first[:, 0].round(6).tolist()
                row["ssim"] = first[:, 1].round(7).tolist()
                row["quality"] = dict(
                    psnr=round(stats["psnr"], 6),
                    ssim=round(stats["ssim"], 7),
                    psnr_p10=round(float(np.percentile(first[:, 0], 10)), 6),
                )
            elif stats["gaussians"] != row["gaussians"] or not np.allclose(
                scores, first, rtol=0, atol=[1e-4, 1e-5]
            ):
                raise ValueError(f"Reconstruction changed on repeat {name}")
            trials.append(round(stats["seconds"], 5))
        row["forward_seconds"] = trials
    return study


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--select-only", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--continuous",
        dest="policy",
        action="store_const",
        const="c",
        help="Use cumulative targets instead of fixed bins",
    )
    mode.add_argument(
        "--floor-only",
        dest="policy",
        action="store_const",
        const="f",
        help="Test the coverage constraint without motion quotas",
    )
    parser.set_defaults(policy="d")
    args = parser.parse_args()
    data = load_split(hashlib.sha256(args.video.read_bytes()).hexdigest())
    if data is None:
        parser.error("Use a video matching a recorded split.")
    if args.out.exists():
        parser.error("Use a new output directory to preserve previous runs.")
    result = prepare(args.video, data, args.policy)
    args.out.mkdir(parents=True)
    (args.out / "selection.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    if not args.select_only:
        data["variants"] = {k: result["variants"][v] for k, v in result["runs"].items()}
        replay(args.video, data, list(result["runs"]), args.out, parser)
        summary = summarize(args.out)
        (args.out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
