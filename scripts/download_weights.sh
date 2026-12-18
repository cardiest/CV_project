#!/usr/bin/env bash
# Download AnySplat and VGGT-1B weights from the HuggingFace mirror.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ROOT
PY="$ROOT/envs/anysplat/bin/python"
export HF_HOME="${HF_HOME:-$ROOT/.cache/huggingface}"
export HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}"
mkdir -p "$ROOT/models/anysplat" "$ROOT/models/vggt-1b" "$HF_HOME"

if [ ! -x "$PY" ]; then
  echo "Environment not found: $PY"
  echo "Run: bash $ROOT/scripts/setup_env.sh"
  exit 1
fi

"$PY" - <<'PY'
import os
import sys
from huggingface_hub import snapshot_download

root = os.environ["ROOT"]
jobs = [
    ("lhjiang/anysplat", os.path.join(root, "models", "anysplat"), 2944896024),
    ("facebook/VGGT-1B", os.path.join(root, "models", "vggt-1b"), 5026367224),
]

for repo, local_dir, expected in jobs:
    print(f"[download] {repo} -> {local_dir}", flush=True)
    snapshot_download(
        repo_id=repo,
        local_dir=local_dir,
        allow_patterns=["config.json", "model.safetensors"],
    )
    path = os.path.join(local_dir, "model.safetensors")
    size = os.path.getsize(path)
    print(f"  {path}: {size} bytes (expected {expected})", flush=True)
    if size != expected:
        raise SystemExit(f"unexpected size for {repo}: {size} != {expected}")
print("[ok] weights downloaded", flush=True)
PY
