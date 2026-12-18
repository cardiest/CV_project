#!/usr/bin/env bash
# Extract frames from a video for AnySplat.
# Usage: bash scripts/extract_frames.sh VIDEO OUT_DIR [FPS]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ $# -lt 2 ]; then
  echo "Usage: bash $0 VIDEO OUT_DIR [FPS=2]"
  exit 1
fi

VIDEO="$1"
OUT_DIR="$2"
FPS="${3:-2}"
PY="$ROOT/envs/anysplat/bin/python"
mkdir -p "$OUT_DIR"

FFMPEG="${FFMPEG:-}"
if [ -z "$FFMPEG" ]; then
  if command -v ffmpeg >/dev/null 2>&1; then
    FFMPEG="ffmpeg"
  elif [ -x "$PY" ]; then
    FFMPEG="$("$PY" -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')"
  else
    echo "ffmpeg not found. Install ffmpeg or imageio-ffmpeg."
    exit 1
  fi
fi

"$FFMPEG" -hide_banner -loglevel error -i "$VIDEO" \
  -vf "fps=$FPS" -q:v 2 "$OUT_DIR/%04d.jpg"
echo "[done] frames: $(find "$OUT_DIR" -maxdepth 1 -name '*.jpg' | wc -l) -> $OUT_DIR"
