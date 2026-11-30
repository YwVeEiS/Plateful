#!/usr/bin/env bash
# Baut die Laufzeit der Android-App (Snapmaker Orca + Python für Linux arm64) in einem Docker-Container.
# Braucht Docker mit arm64 (am Mac mit Apple-Prozessor z. B. colima: brew install colima docker; colima start).
# Ergebnis: apps/android/build/runtime/ (lib/arm64-v8a, assets, runtime.txt). Dauert einige Minuten, lädt
# Orca von GitHub, die GNOME-Runtime von Flathub, Pakete von Ubuntu und PyPI (zusammen gut 1 GB).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
OUT="$HERE/../build/runtime"
mkdir -p "$OUT"
docker run --rm --platform linux/arm64 \
  -v "$HERE:/src:ro" -v "$ROOT/backend/requirements.txt:/req/requirements.txt:ro" -v "$OUT:/out" \
  ubuntu:24.04 bash /src/inside.sh
