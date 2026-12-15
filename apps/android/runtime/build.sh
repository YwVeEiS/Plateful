#!/usr/bin/env bash
# Builds the runtime of the Android app (Snapmaker Orca + Python for Linux arm64) in a Docker container.
# Needs Docker with arm64 (on a Mac with Apple silicon e.g. colima: brew install colima docker; colima start).
# Result: apps/android/build/runtime/ (lib/arm64-v8a, assets, runtime.txt). Takes a few minutes, downloads
# Orca from GitHub, the GNOME runtime from Flathub, packages from Ubuntu and PyPI (a good 1 GB together).
#   PROFILE_VENDORS=Snapmaker,BBL   only pack these vendors' Orca profiles (default: all, any printer works)
# build.sh --inputs-hash prints the checksum of everything the runtime is built from (../build.sh compares it
# with runtime.txt to know when to build again).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
OUT="$HERE/../build/runtime"
REQ="$ROOT/backend/requirements-device.txt"
INPUTS=$( { cat "$REQ" "$HERE"/*.sh "$HERE"/*.py; echo "vendors=${PROFILE_VENDORS:-}"; } | shasum -a 256 | cut -d' ' -f1)
if [ "${1:-}" = "--inputs-hash" ]; then echo "$INPUTS"; exit 0; fi
mkdir -p "$OUT"
docker run --rm --platform linux/arm64 -e PROFILE_VENDORS="${PROFILE_VENDORS:-}" -e INPUTS="$INPUTS" \
  -v "$HERE:/src:ro" -v "$REQ:/req/requirements.txt:ro" -v "$ROOT/backend:/backend:ro" -v "$OUT:/out" \
  ubuntu:24.04 bash /src/inside.sh
