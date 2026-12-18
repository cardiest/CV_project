#!/usr/bin/env bash
# Run the upstream AnySplat inference.py (also renders rgb.mp4 / depth.mp4).
# The patch in patches/anysplat_local_paths.patch makes inference.py read
# ANYSPLAT_MODEL_DIR and FRAMES_DIR from the environment.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$ROOT/envs/anysplat/bin/python"

export ANYSPLAT_MODEL_DIR="${ANYSPLAT_MODEL_DIR:-$ROOT/models/anysplat}"
export VGGT_MODEL_DIR="${VGGT_MODEL_DIR:-$ROOT/models/vggt-1b}"
export FRAMES_DIR="${FRAMES_DIR:-$ROOT/frames/classroom}"
export HF_HUB_OFFLINE=1
export PYTORCH_CUDA_ALLOC_CONF="${PYTORCH_CUDA_ALLOC_CONF:-expandable_segments:True}"

cd "$ROOT/AnySplat"
"$PY" inference.py
