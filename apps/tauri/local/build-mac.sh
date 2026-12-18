#!/usr/bin/env bash
# Builds the Mac app with local mode: backend (PyInstaller) and web app go into the app (about 40 MB).
# The app downloads Snapmaker Orca itself the first time local mode starts (src-tauri/src/orca.rs).
# Usage: apps/tauri/local/build-mac.sh
#   ORCA_BUNDLE=1   bundle Orca (usable offline, app about 530 MB)
#   ORCA_APP=/path/to/Snapmaker\ Orca.app   (for ORCA_BUNDLE, default: /Applications/Snapmaker Orca.app, the version
#                   in src-tauri/src/orca.rs, currently 2.4.2)
#   PLATEFUL_APP_ID=org.example.plateful   own bundle id (default: identifier in tauri.conf.json)
# Result: apps/tauri/src-tauri/target/release/bundle/macos/Plateful.app
# Only the slim app without local mode: cd apps/tauri && npx tauri build --bundles app
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
ORCA_APP="${ORCA_APP:-/Applications/Snapmaker Orca.app}"
DIST="$HERE/dist"
VENV="$HERE/.venv"
PY="${PYTHON:-python3.13}"

step() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

if [ "${ORCA_BUNDLE:-0}" = 1 ] && [ ! -x "$ORCA_APP/Contents/MacOS/Snapmaker_Orca" ]; then
  echo "Snapmaker Orca not found: $ORCA_APP" >&2; exit 1
fi
if [ "${ORCA_BUNDLE:-0}" = 1 ]; then
  # the bundled Orca must be the version the backend's workarounds and the profile names were checked with
  WANT=$(sed -n 's/^pub const VERSION: &str = "\(.*\)";/\1/p' "$HERE/../src-tauri/src/orca.rs")
  HAVE=$(defaults read "$ORCA_APP/Contents/Info" CFBundleShortVersionString 2>/dev/null || true)
  if [ "$HAVE" != "$WANT" ]; then
    echo "Snapmaker Orca $WANT needed, $ORCA_APP is ${HAVE:-unknown}" >&2; exit 1
  fi
fi
rm -rf "$DIST" && mkdir -p "$DIST"

step "Build the web app"
# the same version the app passes to the backend (PLATEFUL_VERSION = version from Cargo.toml, local.rs);
# without it the web app shows "dev" and doesn't compare its version with the backend's
VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' "$HERE/../src-tauri/Cargo.toml" | head -1)
(cd "$ROOT/frontend" && VITE_APP_VERSION="$VERSION" npm run build >/dev/null)
cp -R "$ROOT/frontend/dist" "$DIST/web"

step "Pack the backend (PyInstaller)"
if [ ! -x "$VENV/bin/python" ]; then
  "$PY" -m venv "$VENV"
fi
# the app's packages (without Web Push: the app's WebView can't subscribe to it)
"$VENV/bin/pip" install -q -r "$ROOT/backend/requirements-device.txt" -r "$HERE/requirements-build.txt"
"$VENV/bin/pyinstaller" --noconfirm --clean --log-level WARN \
  --name plateful-server --onedir \
  --distpath "$HERE/build/dist" --workpath "$HERE/build/work" --specpath "$HERE/build" \
  --paths "$ROOT/backend" \
  --collect-submodules app --collect-submodules uvicorn \
  --collect-data argon2 --copy-metadata fastapi \
  --exclude-module pywebpush --exclude-module py_vapid \
  --add-data "$ROOT/backend/app/migrations:app/migrations" \
  --add-data "$ROOT/backend/app/profiles_extra:app/profiles_extra" \
  "$ROOT/backend/local_main.py"
mv "$HERE/build/dist/plateful-server" "$DIST/server"

if [ "${ORCA_BUNDLE:-0}" = 1 ]; then
  step "Bundle Snapmaker Orca"
  mkdir -p "$DIST/orca"
  ditto "$ORCA_APP" "$DIST/orca/Snapmaker Orca.app"
fi

step "Build the app"
ID_CONF=()
[ -n "${PLATEFUL_APP_ID:-}" ] && ID_CONF=(--config "{\"identifier\":\"$PLATEFUL_APP_ID\"}")
cd "$HERE/.." && npx tauri build --bundles app --config src-tauri/tauri.local.conf.json "${ID_CONF[@]}"
echo
echo "Done: $HERE/../src-tauri/target/release/bundle/macos/Plateful.app"
