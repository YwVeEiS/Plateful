#!/usr/bin/env bash
# Baut die Mac-App mit lokalem Modus: Backend (PyInstaller) und WebApp kommen in die App (ca. 50 MB).
# Snapmaker Orca lädt die App beim ersten Start des lokalen Modus selbst (src-tauri/src/orca.rs).
# Aufruf: apps/tauri/local/build-mac.sh
#   ORCA_BUNDLE=1   Orca fest einbauen (offline nutzbar, App ca. 530 MB)
#   ORCA_APP=/Pfad/zu/Snapmaker\ Orca.app   (für ORCA_BUNDLE, Standard: /Applications/Snapmaker Orca.app, Version 2.4.1)
#   PLATEFUL_APP_ID=org.example.plateful   eigene Bundle-Kennung (Standard: identifier in tauri.conf.json)
# Ergebnis: apps/tauri/src-tauri/target/release/bundle/macos/Plateful.app
# Nur die schlanke App ohne lokalen Modus: cd apps/tauri && npx tauri build --bundles app
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
ORCA_APP="${ORCA_APP:-/Applications/Snapmaker Orca.app}"
DIST="$HERE/dist"
VENV="$HERE/.venv"
PY="${PYTHON:-python3.13}"

step() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

if [ "${ORCA_BUNDLE:-0}" = 1 ] && [ ! -x "$ORCA_APP/Contents/MacOS/Snapmaker_Orca" ]; then
  echo "Snapmaker Orca nicht gefunden: $ORCA_APP" >&2; exit 1
fi
rm -rf "$DIST" && mkdir -p "$DIST"

step "WebApp bauen"
# dieselbe Version, die die App dem Backend mitgibt (PLATEFUL_VERSION = Version aus Cargo.toml, local.rs);
# ohne sie zeigt die WebApp „dev“ und vergleicht ihre Version nicht mit der des Backends
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' "$HERE/../src-tauri/Cargo.toml" | head -1)
(cd "$ROOT/frontend" && VITE_APP_VERSION="$VERSION" npm run build >/dev/null)
cp -R "$ROOT/frontend/dist" "$DIST/web"

step "Backend packen (PyInstaller)"
if [ ! -x "$VENV/bin/python" ]; then
  "$PY" -m venv "$VENV"
fi
"$VENV/bin/pip" install -q -r "$ROOT/backend/requirements.txt" -r "$HERE/requirements-build.txt"
"$VENV/bin/pyinstaller" --noconfirm --clean --log-level WARN \
  --name plateful-server --onedir \
  --distpath "$HERE/build/dist" --workpath "$HERE/build/work" --specpath "$HERE/build" \
  --paths "$ROOT/backend" \
  --collect-submodules app --collect-submodules uvicorn \
  --collect-data argon2 --copy-metadata fastapi \
  "$ROOT/backend/local_main.py"
mv "$HERE/build/dist/plateful-server" "$DIST/server"

if [ "${ORCA_BUNDLE:-0}" = 1 ]; then
  step "Snapmaker Orca einbauen"
  mkdir -p "$DIST/orca"
  ditto "$ORCA_APP" "$DIST/orca/Snapmaker Orca.app"
fi

step "App bauen"
ID_CONF=()
[ -n "${PLATEFUL_APP_ID:-}" ] && ID_CONF=(--config "{\"identifier\":\"$PLATEFUL_APP_ID\"}")
cd "$HERE/.." && npx tauri build --bundles app --config src-tauri/tauri.local.conf.json "${ID_CONF[@]}"
echo
echo "Fertig: $HERE/../src-tauri/target/release/bundle/macos/Plateful.app"
