#!/usr/bin/env bash
# Create the Python 3.10 environment and install AnySplat inference dependencies.
# Tested on Ubuntu 22.04 + CUDA 12.1 toolkit + Python 3.10.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_DIR="${ANYSPLAT_ENV_DIR:-$ROOT/envs/anysplat}"
PY="$ENV_DIR/bin/python"
CONDA="${CONDA_EXE:-conda}"
if ! command -v "$CONDA" >/dev/null 2>&1 && [ -x /root/miniconda3/bin/conda ]; then
  CONDA=/root/miniconda3/bin/conda
fi

export PIP_CACHE_DIR="${PIP_CACHE_DIR:-$ROOT/.cache/pip}"
export TMPDIR="${TMPDIR:-$ROOT/.tmp}"
export CONDA_PKGS_DIRS="${CONDA_PKGS_DIRS:-$ROOT/.cache/conda_pkgs}"
if [ -z "${CUDA_HOME:-}" ] && [ -d /usr/local/cuda-12.1 ]; then
  export CUDA_HOME=/usr/local/cuda-12.1
fi
if [ -n "${CUDA_HOME:-}" ]; then
  export PATH="$CUDA_HOME/bin:$PATH"
fi

mkdir -p "$ROOT/.cache/pip" "$ROOT/.tmp" "$ROOT/wheels" "$ROOT/models" \
         "$ROOT/frames/classroom" "$ROOT/outputs"

if [ ! -d "$ROOT/AnySplat" ]; then
  bash "$ROOT/scripts/clone_anysplat.sh"
fi

if [ ! -x "$PY" ]; then
  echo "[env] creating Python 3.10 environment at $ENV_DIR"
  "$CONDA" create -p "$ENV_DIR" python=3.10 -y
fi

# PyTorch wheels. SJTU mirror is usually faster in China; override TORCH_MIRROR if needed.
TORCH_MIRROR="${TORCH_MIRROR:-https://mirror.sjtu.edu.cn/pytorch-wheels/cu121}"
fetch() {
  local url="$1" out="$2"
  if [ ! -s "$out" ]; then
    echo "[download] $url"
    curl -L --retry 8 --retry-delay 3 --retry-all-errors -C - -o "$out" "$url"
  fi
}

TORCH_WHEELS=(
  "torch-2.2.0+cu121-cp310-cp310-linux_x86_64.whl"
  "torchvision-0.17.0+cu121-cp310-cp310-linux_x86_64.whl"
  "torchaudio-2.2.0+cu121-cp310-cp310-linux_x86_64.whl"
)
for whl in "${TORCH_WHEELS[@]}"; do
  fetch "$TORCH_MIRROR/${whl//+/%2B}" "$ROOT/wheels/$whl"
done

echo "[install] torch 2.2.0+cu121"
"$PY" -m pip install --no-cache-dir \
  "$ROOT/wheels/torch-2.2.0+cu121-cp310-cp310-linux_x86_64.whl" \
  "$ROOT/wheels/torchvision-0.17.0+cu121-cp310-cp310-linux_x86_64.whl" \
  "$ROOT/wheels/torchaudio-2.2.0+cu121-cp310-cp310-linux_x86_64.whl"

echo "[install] Python packages"
"$PY" -m pip install --no-cache-dir -r "$ROOT/requirements.txt"
"$PY" -m pip install --no-cache-dir xformers==0.0.24
"$PY" -m pip install --no-cache-dir ninja

fetch "https://data.pyg.org/whl/torch-2.2.0+cu121/torch_scatter-2.1.2%2Bpt22cu121-cp310-cp310-linux_x86_64.whl" \
      "$ROOT/wheels/torch_scatter-2.1.2+pt22cu121-cp310-cp310-linux_x86_64.whl"
fetch "https://gh-proxy.com/https://github.com/nerfstudio-project/gsplat/releases/download/v1.4.0/gsplat-1.4.0%2Bpt22cu121-cp310-cp310-linux_x86_64.whl" \
      "$ROOT/wheels/gsplat-1.4.0+pt22cu121-cp310-cp310-linux_x86_64.whl"
"$PY" -m pip install --no-cache-dir \
  "$ROOT/wheels/torch_scatter-2.1.2+pt22cu121-cp310-cp310-linux_x86_64.whl" \
  "$ROOT/wheels/gsplat-1.4.0+pt22cu121-cp310-cp310-linux_x86_64.whl"

echo "[build] curope CUDA extension"
(
  cd "$ROOT/AnySplat/src/model/encoder/backbone/croco/curope"
  "$PY" setup.py build_ext --inplace
)

echo "[ok] environment ready: $ENV_DIR"
echo "Next: bash $ROOT/scripts/download_weights.sh"
