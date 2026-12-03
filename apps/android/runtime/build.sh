#!/usr/bin/env bash
# Builds the runtime of the Android app (Snapmaker Orca + Python for Linux arm64) in a Docker container.
# Needs Docker with arm64 (on a Mac with Apple silicon e.g. colima: brew install colima docker; colima start).
# Result: apps/android/build/runtime/ (lib/arm64-v8a, assets, runtime.txt). Takes a few minutes, downloads
# Orca from GitHub, the GNOME runtime from Flathub, packages from Ubuntu and PyPI (a good 1 GB together).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
OUT="$HERE/../build/runtime"
mkdir -p "$OUT"
docker run --rm --platform linux/arm64 \
  -v "$HERE:/src:ro" -v "$ROOT/backend/requirements.txt:/req/requirements.txt:ro" -v "$OUT:/out" \
  ubuntu:24.04 bash /src/inside.sh
