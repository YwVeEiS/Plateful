#!/usr/bin/env bash
# Builds Plateful for iOS and iPadOS with xcodebuild (Xcode 16 or newer, no other tools).
#
# Usage: apps/ios/build.sh [--sim [device]] [--device]
#   (none)       build for the simulator only
#   --sim        build for the simulator, install and start it (device: name or UDID, otherwise the booted one)
#   --device     build for iPhone/iPad (needs PLATEFUL_TEAM); install it with Xcode or `xcrun devicectl`
#   DEBUG=1      Debug build, the web view can be inspected with Safari (Develop menu)
#   PLATEFUL_APP_ID   bundle id. Set your own before building, e.g. org.example.plateful; the default is the
#                     placeholder com.example.plateful
#   PLATEFUL_TEAM     Apple team id for signing on a device (Xcode → Settings → Accounts)
#   PLATEFUL_BUILD_NUMBER   CFBundleVersion (default: number of Git commits); must grow with every TestFlight upload
#   DEVELOPER_DIR     Xcode (default: /Applications/Xcode.app, even if xcode-select points to the Command Line Tools)
# Result: apps/ios/build/xcode/<Configuration>-<iphonesimulator|iphoneos>/Plateful.app
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
B="$HERE/build"
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
APP_ID="${PLATEFUL_APP_ID:-com.example.plateful}"
CONFIG=$([ -n "${DEBUG:-}" ] && echo Debug || echo Release)
step() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

MODE=sim-build
SIM=""
case "${1:-}" in
  --sim) MODE=sim; SIM="${2:-}" ;;
  --device) MODE=device ;;
  "") ;;
  *) echo "Unknown option: $1" >&2; exit 2 ;;
esac
[ -d "$DEVELOPER_DIR" ] || { echo "Xcode not found: $DEVELOPER_DIR (set DEVELOPER_DIR)" >&2; exit 1; }

VERSION=$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$ROOT/apps/tauri/package.json")
if git -C "$ROOT" rev-parse HEAD >/dev/null 2>&1; then
  CODE="${PLATEFUL_BUILD_NUMBER:-$(git -C "$ROOT" rev-list --count HEAD)}"
  NAME="$VERSION-$(git -C "$ROOT" rev-parse --short HEAD)"
else
  CODE="${PLATEFUL_BUILD_NUMBER:-1}"
  NAME="$VERSION"
fi
step "Plateful $NAME ($APP_ID, build $CODE, $CONFIG)"
[ "$APP_ID" = com.example.plateful ] && echo "Note: placeholder id com.example.plateful, set your own with PLATEFUL_APP_ID."

step "Start page and icon"
rm -rf "$B/start" "$B/Assets.xcassets"
mkdir -p "$B/start" "$B/Assets.xcassets/AppIcon.appiconset"
cp "$ROOT/apps/tauri/src/connect.js" "$ROOT/apps/tauri/src/icon.png" "$HERE/start/ios.js" "$B/start/"
# ios.js before connect.js: replaces the Tauri calls
perl -pe 's#<script src="connect.js"></script>#<script src="ios.js"></script><script src="connect.js"></script>#' \
  "$ROOT/apps/tauri/src/index.html" > "$B/start/index.html"
grep -q 'ios.js' "$B/start/index.html"
# App icons must not have an alpha channel: through JPEG and back
sips -s format jpeg "$ROOT/docs/icon-full-1024.png" --out "$B/icon.jpg" >/dev/null
sips -z 1024 1024 -s format png "$B/icon.jpg" --out "$B/Assets.xcassets/AppIcon.appiconset/icon-1024.png" >/dev/null
cat > "$B/Assets.xcassets/Contents.json" <<'JSON'
{ "info": { "author": "xcode", "version": 1 } }
JSON
cat > "$B/Assets.xcassets/AppIcon.appiconset/Contents.json" <<'JSON'
{
  "images": [{ "filename": "icon-1024.png", "idiom": "universal", "platform": "ios", "size": "1024x1024" }],
  "info": { "author": "xcode", "version": 1 }
}
JSON

SETTINGS=(PRODUCT_BUNDLE_IDENTIFIER="$APP_ID" MARKETING_VERSION="$VERSION" CURRENT_PROJECT_VERSION="$CODE"
  PLATEFUL_VERSION_NAME="$NAME" SYMROOT="$B/xcode" OBJROOT="$B/obj")

if [ "$MODE" = device ]; then
  [ -n "${PLATEFUL_TEAM:-}" ] || { echo "PLATEFUL_TEAM is missing (Apple team id)" >&2; exit 1; }
  step "Build for iPhone/iPad"
  xcodebuild -quiet -project "$HERE/Plateful.xcodeproj" -target Plateful -configuration "$CONFIG" -sdk iphoneos \
    -allowProvisioningUpdates DEVELOPMENT_TEAM="$PLATEFUL_TEAM" "${SETTINGS[@]}" build
  APP="$B/xcode/$CONFIG-iphoneos/Plateful.app"
else
  step "Build for the simulator"
  xcodebuild -quiet -project "$HERE/Plateful.xcodeproj" -target Plateful -configuration "$CONFIG" \
    -sdk iphonesimulator CODE_SIGN_IDENTITY=- "${SETTINGS[@]}" build
  APP="$B/xcode/$CONFIG-iphonesimulator/Plateful.app"
fi
echo "Done: $APP ($(du -sh "$APP" | cut -f1))"

if [ "$MODE" = sim ]; then
  step "Install and start in the simulator"
  TARGET="${SIM:-booted}"
  [ -n "$SIM" ] && { xcrun simctl boot "$SIM" 2>/dev/null || true; }
  xcrun simctl install "$TARGET" "$APP"
  xcrun simctl launch "$TARGET" "$APP_ID"
fi
