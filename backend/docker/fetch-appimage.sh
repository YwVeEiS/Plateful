#!/bin/sh
# fetch-appimage.sh <owner/repo> <tag> <muster im Dateinamen> <zielordner>
# Laedt die passende AppImage eines GitHub-Releases, prueft die sha256 (falls GitHub sie liefert)
# und entpackt sie nach <zielordner>.
set -eu
REPO="$1"; TAG="$2"; PATTERN="$3"; DEST="$4"
TMP="$(mktemp -d)"
curl -fsSL -o "$TMP/release.json" "https://api.github.com/repos/$REPO/releases/tags/$TAG"
URL=$(jq -r --arg p "$PATTERN" 'first(.assets[] | select((.name | test($p)) and (.name | endswith(".AppImage"))) | .browser_download_url) // empty' "$TMP/release.json")
DIGEST=$(jq -r --arg p "$PATTERN" 'first(.assets[] | select((.name | test($p)) and (.name | endswith(".AppImage"))) | .digest) // empty' "$TMP/release.json")
[ -n "$URL" ] || { echo "Keine AppImage mit '$PATTERN' in $REPO $TAG" >&2; exit 1; }
echo "Lade $URL"
curl -fL -o "$TMP/app.AppImage" "$URL"
if [ -n "$DIGEST" ]; then echo "${DIGEST#sha256:}  $TMP/app.AppImage" | sha256sum -c -; else echo "Keine Pruefsumme von GitHub fuer $REPO"; fi
chmod +x "$TMP/app.AppImage"
cd "$TMP" && ./app.AppImage --appimage-extract >/dev/null
mv "$TMP/squashfs-root" "$DEST"
chmod -R a+rX "$DEST"
rm -rf "$TMP"
