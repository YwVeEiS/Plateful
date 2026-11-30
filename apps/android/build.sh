#!/usr/bin/env bash
# Baut Plateful für Android (arm64) als APK, ohne Gradle: javac, d8, aapt2, zipalign und apksigner aus dem
# Android-SDK (build-tools 35, platform android-35) und ein JDK 17+.
#
# Aufruf: apps/android/build.sh [--install [Gerät]]
#   --install            danach per adb installieren (Gerät: Seriennummer bzw. IP:Port, sonst das einzige)
#   DEBUG=1              WebView per chrome://inspect untersuchbar
#   PLATEFUL_APP_ID      App-Kennung (applicationId). Vor dem Bauen auf eine eigene setzen, z. B.
#                        org.example.plateful; Standard ist der Platzhalter com.example.plateful
#   PLATEFUL_VERSION_CODE   versionCode (Standard: Zahl der Git-Commits); muss bei jedem Update steigen
#   ANDROID_HOME, JAVA_HOME   Standard: Homebrew (android-commandlinetools, openjdk@21)
# Ergebnis: apps/android/build/Plateful.apk
#
# Die Laufzeit (Orca + Python, runtime/build.sh, braucht Docker) wird nur gebaut, wenn sie fehlt oder sich
# backend/requirements.txt geändert hat. Signiert wird mit ~/.android/plateful.keystore (wird beim ersten Mal
# angelegt, Passwort daneben in plateful.keystore.pass). Gut aufheben: Ein Update muss mit demselben Schlüssel
# signiert sein, sonst lässt es sich nur nach Deinstallieren installieren, und dann sind die lokalen Daten weg.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
B="$HERE/build"
ANDROID_HOME="${ANDROID_HOME:-/opt/homebrew/share/android-commandlinetools}"
JAVA_HOME="${JAVA_HOME:-/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home}"
export JAVA_HOME PATH="$JAVA_HOME/bin:$PATH"
BT="$ANDROID_HOME/build-tools/35.0.0"
JAR="$ANDROID_HOME/platforms/android-35/android.jar"
KS="${PLATEFUL_KEYSTORE:-$HOME/.android/plateful.keystore}"
APP_ID="${PLATEFUL_APP_ID:-com.example.plateful}"
step() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

for f in "$BT/aapt2" "$BT/d8" "$JAR" "$JAVA_HOME/bin/javac"; do
  [ -e "$f" ] || { echo "Fehlt: $f (README: Android-App bauen)" >&2; exit 1; }
done

RT="$B/runtime"
REQ=$(shasum -a 256 "$ROOT/backend/requirements.txt" | cut -d' ' -f1)
if ! grep -qs "requirements_sha256=$REQ" "$RT/runtime.txt"; then
  step "Laufzeit bauen (Orca + Python, Docker)"
  "$HERE/runtime/build.sh"
fi
ORCA_VERSION=$(sed -n 's/^orca=//p' "$RT/runtime.txt")

VERSION=$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$ROOT/apps/tauri/package.json")
if git -C "$ROOT" rev-parse HEAD >/dev/null 2>&1; then
  CODE="${PLATEFUL_VERSION_CODE:-$(git -C "$ROOT" rev-list --count HEAD)}"
  NAME="$VERSION-$(git -C "$ROOT" rev-parse --short HEAD)"
else
  CODE="${PLATEFUL_VERSION_CODE:-1}"
  NAME="$VERSION"
fi
step "Plateful $NAME ($APP_ID, versionCode $CODE, Orca $ORCA_VERSION)"
[ "$APP_ID" = com.example.plateful ] && echo "Hinweis: Platzhalter-Kennung com.example.plateful, eigene per PLATEFUL_APP_ID setzen."
rm -rf "$B/apk" && mkdir -p "$B/apk/assets/start" "$B/apk/res" "$B/apk/gen/app/plateful" "$B/apk/classes"

step "WebApp bauen"
(cd "$ROOT/frontend" && VITE_APP_VERSION="$NAME" npm run build >/dev/null)
(cd "$ROOT/frontend/dist" && zip -qr -9 "$B/apk/assets/web.zip" .)

step "Backend und Startseite"
(cd "$ROOT/backend" && zip -qr -9 "$B/apk/assets/backend.zip" app local_main.py -x '*/__pycache__/*' '*.pyc')
cp "$ROOT/apps/tauri/src/connect.js" "$ROOT/apps/tauri/src/icon.png" "$HERE/start/android.js" "$B/apk/assets/start/"
# android.js vor connect.js: ersetzt die Tauri-Aufrufe
perl -pe 's#<script src="connect.js"></script>#<script src="android.js"></script><script src="connect.js"></script>#' \
  "$ROOT/apps/tauri/src/index.html" > "$B/apk/assets/start/index.html"
grep -q 'android.js' "$B/apk/assets/start/index.html"
cp "$RT"/assets/* "$B/apk/assets/"

step "Symbole"
cp -R "$HERE/res/." "$B/apk/res/"
for d in mdpi:48 hdpi:72 xhdpi:96 xxhdpi:144 xxxhdpi:192; do
  mkdir -p "$B/apk/res/mipmap-${d%%:*}"
  sips -z "${d##*:}" "${d##*:}" "$ROOT/docs/icon-full-1024.png" --out "$B/apk/res/mipmap-${d%%:*}/ic_launcher.png" >/dev/null
done

step "Java übersetzen"
cat > "$B/apk/gen/app/plateful/BuildInfo.java" <<JAVA
package app.plateful;

/** Von apps/android/build.sh erzeugt */
final class BuildInfo {
    static final String VERSION = "$NAME";
    static final String ORCA_VERSION = "$ORCA_VERSION";
    static final boolean DEBUG = $([ -n "${DEBUG:-}" ] && echo true || echo false);
}
JAVA
"$BT/aapt2" compile --dir "$B/apk/res" -o "$B/apk/res.zip"
"$BT/aapt2" link -I "$JAR" --manifest "$HERE/AndroidManifest.xml" -R "$B/apk/res.zip" -A "$B/apk/assets" \
  --rename-manifest-package "$APP_ID" --custom-package app.plateful \
  --java "$B/apk/gen" --min-sdk-version 29 --target-sdk-version 35 \
  --version-code "$CODE" --version-name "$NAME" --auto-add-overlay -o "$B/apk/base.apk"
javac -nowarn -Xlint:-options --release 17 -cp "$JAR" -d "$B/apk/classes" \
  $(find "$HERE/java" "$B/apk/gen" -name '*.java')
"$BT/d8" --release --min-api 29 --lib "$JAR" --output "$B/apk" $(find "$B/apk/classes" -name '*.class')

step "APK packen und signieren"
cp "$B/apk/base.apk" "$B/apk/unsigned.apk"
(cd "$B/apk" && zip -q unsigned.apk classes.dex)
(cd "$RT" && zip -qr -9 "$B/apk/unsigned.apk" lib)
"$BT/zipalign" -f -p 4 "$B/apk/unsigned.apk" "$B/apk/aligned.apk"
if [ ! -f "$KS" ]; then
  mkdir -p "$(dirname "$KS")"
  (umask 077 && head -c 24 /dev/urandom | base64 | tr -d '/+=' > "$KS.pass")
  keytool -genkeypair -keystore "$KS" -storepass:file "$KS.pass" -keypass:file "$KS.pass" -alias plateful \
    -keyalg RSA -keysize 3072 -validity 10000 -dname "CN=Plateful" >/dev/null
  echo "Neuer Signierschlüssel: $KS (Passwort in $KS.pass) – bitte sichern."
fi
"$BT/apksigner" sign --ks "$KS" --ks-pass "file:$KS.pass" --ks-key-alias plateful --out "$B/Plateful.apk" "$B/apk/aligned.apk"
ls -lh "$B/Plateful.apk" | awk '{print "Fertig: '"$B"'/Plateful.apk (" $5 ")"}'

if [ "${1:-}" = "--install" ]; then
  step "Installieren"
  adb ${2:+-s "$2"} install -r "$B/Plateful.apk"
fi
