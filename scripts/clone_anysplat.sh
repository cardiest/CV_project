#!/usr/bin/env bash
# Clone AnySplat at the tested commit and apply the local-weight patch.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ANYSPLAT_DIR="${ANYSPLAT_DIR:-$ROOT/AnySplat}"
ANYSPLAT_URL="${ANYSPLAT_URL:-https://gh-proxy.com/https://github.com/InternRobotics/AnySplat.git}"
ANYSPLAT_COMMIT="${ANYSPLAT_COMMIT:-5f5e208a7dd57d52e43ea0d553a95eab526e8775}"
PATCH="$ROOT/patches/anysplat_local_paths.patch"

if [ ! -d "$ANYSPLAT_DIR/.git" ]; then
  echo "[clone] $ANYSPLAT_URL -> $ANYSPLAT_DIR"
  git clone "$ANYSPLAT_URL" "$ANYSPLAT_DIR"
fi

if [ "$(git -C "$ANYSPLAT_DIR" rev-parse HEAD)" != "$ANYSPLAT_COMMIT" ]; then
  echo "[checkout] $ANYSPLAT_COMMIT"
  git -C "$ANYSPLAT_DIR" checkout "$ANYSPLAT_COMMIT"
fi

if [ -f "$PATCH" ]; then
  if git -C "$ANYSPLAT_DIR" apply --check "$PATCH" >/dev/null 2>&1; then
    git -C "$ANYSPLAT_DIR" apply "$PATCH"
    echo "[patch] applied $PATCH"
  else
    echo "[patch] skipped (already applied or incompatible) - check manually"
  fi
fi

echo "[done] AnySplat is at $ANYSPLAT_DIR"
