#!/bin/sh
# Startet das Plateful-Backend im Container.
# Liegt unter /code eine eigene Kopie des Backends (Ordner mit app/, requirements.txt, VERSION),
# läuft der Code von dort: neue Versionen brauchen dann kein neues Image, nur die kopierten Dateien.
# Nach dem Kopieren /code/.reload/stamp.py ändern, darauf lädt uvicorn den Code neu.
# Ohne /code läuft der im Image eingebaute Stand.
set -e
set -f  # kein Dateinamen-Globbing: „*“ in den Argumenten muss bleiben
CODE_DIR="${CODE_DIR:-/code}"
PORT="${PORT:-8321}"
# Kamera-Ströme bleiben offen: nach 3 s nicht mehr warten, sonst hängt jeder Neustart
ARGS="--host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips * --timeout-graceful-shutdown 3"

if [ -f "$CODE_DIR/app/main.py" ]; then
  echo "Plateful: Code aus $CODE_DIR ($(cat "$CODE_DIR/VERSION" 2>/dev/null || echo '?'))"
  if ! cmp -s "$CODE_DIR/requirements.txt" /app/requirements.txt; then
    echo "WARNUNG: requirements.txt in $CODE_DIR weicht vom Image ab. Image neu bauen." >&2
  fi
  # Signaldatei muss beim Start schon da sein: uvicorn reagiert nur auf Änderungen, nicht aufs erste Anlegen
  mkdir -p "$CODE_DIR/.reload" 2>/dev/null || true
  [ -f "$CODE_DIR/.reload/stamp.py" ] || echo "# Reload-Signal" > "$CODE_DIR/.reload/stamp.py" 2>/dev/null || true
  cd "$CODE_DIR"
  export CODE_DIR
  # nur das Signal beobachten, nicht app/: sonst lädt uvicorn mitten im Kopieren neu
  exec uvicorn app.main:app $ARGS --reload --reload-dir "$CODE_DIR/.reload"
fi

echo "Plateful: eingebauter Code (${PLATEFUL_VERSION:-dev})"
exec uvicorn app.main:app $ARGS
