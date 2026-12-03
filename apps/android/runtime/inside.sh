#!/usr/bin/env bash
# Baut die Laufzeit der Android-App: Snapmaker Orca und Python für Linux arm64, lauffähig in einer Android-App.
# Läuft im Container ubuntu:24.04 (arm64), gestartet von build.sh. Eingaben: /src (dieser Ordner),
# /req/requirements.txt (Backend), Ergebnis: /out (lib/arm64-v8a/*.so und assets/, von pack.py).
set -euo pipefail
ORCA_VERSION=2.4.1
ORCA_URL="https://github.com/Snapmaker/OrcaSlicer/releases/download/v$ORCA_VERSION/Snapmaker_Orca-Linux-flatpak_V${ORCA_VERSION}_aarch64.flatpak"
ORCA_SHA256=ec11c4b59ae59783b20b79e0d9ea1c9b373644764e6d99fa4d56535891f0f204
# Nur für die Oberfläche nötig (beim Slicen nie aufgerufen), werden durch Stummel ersetzt (stub_libs.py)
STUBS=libwebkit2gtk-4.1.so.0,libjavascriptcoregtk-4.1.so.0,libgstreamer-1.0.so.0,libgstbase-1.0.so.0,libicuuc.so.77,libglycin-2.so.0,libsystemd.so.0
# Profile: nur die Hersteller, die Plateful nutzt (backend/app/engine/catalog.py), plus Orcas Filamentbibliothek
W=/build
step() { printf '\n==> %s\n' "$*"; }

step "Pakete"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends flatpak curl ca-certificates binutils gcc libc6-dev \
  python3 python3-venv tzdata >/dev/null

step "Snapmaker Orca $ORCA_VERSION (Flatpak) und GNOME-Runtime"
curl -fsSL --retry 3 -o /tmp/orca.flatpak "$ORCA_URL"
echo "$ORCA_SHA256  /tmp/orca.flatpak" | sha256sum -c -
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
# Die Trigger am Ende brauchen bwrap (geht im Container nicht), installiert ist trotzdem alles
flatpak install --user -y --noninteractive /tmp/orca.flatpak >/dev/null 2>&1 || true
F=~/.local/share/flatpak
A=$(echo "$F"/app/io.github.Snapmaker.Snapmaker_Orca/aarch64/master/active/files)
RT=$(sed -n 's/^runtime=//p' "$F"/app/io.github.Snapmaker.Snapmaker_Orca/aarch64/master/active/metadata)
R=$(echo "$F"/runtime/"$RT"/active/files)
test -x "$A/bin/snapmaker-orca"
LD="$R/lib/aarch64-linux-gnu/ld-linux-aarch64.so.1"
mkdir -p $W/orca/all $W/orca/lib
cp -L "$A/bin/snapmaker-orca" $W/orca/snapmaker-orca
cp -L "$LD" $W/orca/ld-linux-aarch64.so.1
"$LD" --library-path "$A/lib:$R/lib/aarch64-linux-gnu:$R/lib" --list "$A/bin/snapmaker-orca" \
  | awk '/=>/ {print $3}' | while read -r f; do cp -L "$f" $W/orca/all/; done
python3 /src/stub_libs.py $W/orca/snapmaker-orca $W/orca/all $W/stubs "$STUBS"
while read -r n; do [ -n "$n" ] && cp $W/orca/all/"$n" $W/orca/lib/; done < $W/stubs/keep.txt
find $W/stubs -name '*.so*' -exec cp {} $W/orca/lib/ \;
rm -rf $W/orca/all
mkdir -p $W/profiles
# profiles of every vendor, JSON only (no cover images): about 13 MB, so any printer works on the device
(cd "$A/share/Snapmaker_Orca/profiles" && find . -name '*.json' -exec cp --parents {} $W/profiles/ \;)

step "Python mit den Paketen des Backends"
python3 -m venv /venv
/venv/bin/pip install -q --no-cache-dir -r /req/requirements.txt
PY=$(readlink -f /usr/bin/python3)
V=$(basename "$PY")   # python3.12
mkdir -p $W/py/lib $W/pylib
cp -L "$PY" $W/python
cp -a /usr/lib/"$V" $W/py/lib/
rm -rf $W/py/lib/"$V"/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3,pydoc_data,venv,site-packages,dist-packages} \
  $W/py/lib/"$V"/config-*
cp -a /venv/lib/"$V"/site-packages $W/py/site
rm -rf $W/py/site/{pip,pip-*,setuptools,setuptools-*,_distutils_hack,distutils-precedence.pth}
find $W/py -name __pycache__ -prune -exec rm -rf {} +
{ ldd $W/python; find $W/py -name '*.so*' -exec ldd {} \; ; } 2>/dev/null | awk '/=>/ {print $3}' | sort -u \
  | while read -r f; do cp -L "$f" $W/pylib/; done
cp -L /lib/ld-linux-aarch64.so.1 $W/pylib/

step "glibc für Android anpassen (Seccomp)"
python3 /src/patch_glibc.py $W/orca/ld-linux-aarch64.so.1 $W/orca/lib/libc.so.6 \
  $W/pylib/ld-linux-aarch64.so.1 $W/pylib/libc.so.6

step "Zeitzonen"
mkdir -p $W/zoneinfo
cp -a /usr/share/zoneinfo/. $W/zoneinfo/
rm -rf $W/zoneinfo/right $W/zoneinfo/posix

step "Probe: Python und Orca über den Loader"
PYTHONHOME=$W/py PYTHONPATH=$W/py/site $W/pylib/ld-linux-aarch64.so.1 --library-path $W/pylib $W/python \
  -c "import ssl, sqlite3, fastapi, pydantic_core, argon2, uvicorn; print('python ok')"
$W/orca/ld-linux-aarch64.so.1 --library-path $W/orca/lib $W/orca/snapmaker-orca --help >/dev/null 2>&1 \
  && echo "orca ok"

step "Packen"
cat > $W/runtime.txt <<INFO
orca=$ORCA_VERSION
orca_sha256=$ORCA_SHA256
gnome_runtime=$RT@$(readlink "$F"/runtime/"$RT"/active)
python=$V
requirements_sha256=$(sha256sum /req/requirements.txt | cut -d' ' -f1)
INFO
python3 /src/pack.py $W /out
cat $W/runtime.txt
