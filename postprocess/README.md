# CPU Post-processing Tools

Offline CPU-only utilities for the Mobile 3DGS project.

These tools are optional and do not modify the existing `server/`, `web/`, `deploy/`, or `scripts/run_infer.py` pipeline.

## `select_frames.py`

Quality-aware keyframe selection for extracted AnySplat input frames.

### Motivation

The current pipeline extracts frames at 2 FPS and uniformly samples up to `JOB_FRAMES` (default 31) by index. It does not filter out motion-blurred or over/under-exposed frames before inference.

This utility ranks frames by:

- sharpness (Laplacian variance on grayscale images)
- exposure stability (mean brightness, over-exposed and under-exposed ratios)

It rejects obviously defective frames and then selects a target number of frames across contiguous temporal segments, preserving temporal coverage.

### Usage

    python tools/select_keyframes.py \
      --input-dir frames/classroom \
      --output-dir frames/classroom_selected \
      --target-count 16

Optional metrics output:

    python tools/select_keyframes.py \
      --input-dir frames/classroom \
      --output-dir frames/classroom_selected \
      --target-count 16 \
      --metrics-out results/keyframe_selection_metrics.json

Output directory contains renamed selected frames (`00001.jpg`, ...) plus `selection_metrics.json`.

### Self-test

    python tools/select_keyframes.py --self-test

The self-test generates 31 synthetic frames containing blurred, over-exposed, and normal frames, then verifies that 16 frames are selected and defective frames are rejected.

### Integration note

This tool is intentionally standalone. For experiments, its output directory can be passed to the existing inference script via `FRAMES_DIR`, e.g.:

    FRAMES_DIR=frames/classroom_selected envs/anysplat/bin/python scripts/run_infer.py --frames 16

It does not change the default production pipeline.

## `compare_renders.py`

CPU-only rendered image quality comparison utility.

### Motivation

The project needs quantitative comparison under fixed camera and resolution,
for example:

- lite SOG vs quality SOG renders
- uniformly sampled frames vs quality-selected frames
- raw reconstruction vs compressed renders

### Metrics

- PSNR (dB)
- SSIM on grayscale luminance
- MAE / RMSE / max absolute difference

### Usage

Single image pair:

    python postprocess/compare_renders.py \
      --ref path/to/ref.png \
      --test path/to/test.png \
      --metrics-out results/compare_single.json

Paired directories (matched by sorted filename order):

    python postprocess/compare_renders.py \
      --ref path/to/ref_dir \
      --test path/to/test_dir \
      --metrics-out results/compare_dir.json \
      --heatmap-dir results/diff_heatmaps

### Self-test

    python postprocess/compare_renders.py --self-test

The self-test generates identical, mildly noisy, and heavily blurred/darkened
synthetic pairs and verifies that identical > mild > heavy in quality.