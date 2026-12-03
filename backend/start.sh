#!/bin/sh
# Starts the Plateful backend in the container.
# If there is an own copy of the backend under /code (folder with app/, requirements.txt, VERSION),
# the code runs from there: new versions then need no new image, only the copied files.
# After copying, change /code/.reload/stamp.py; uvicorn then reloads the code.
# Without /code the version built into the image runs.
set -e
set -f  # no file name globbing: "*" in the arguments must stay
CODE_DIR="${CODE_DIR:-/code}"
PORT="${PORT:-8321}"
# camera streams stay open: stop waiting after 3 s, otherwise every restart hangs
ARGS="--host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips * --timeout-graceful-shutdown 3"

if [ -f "$CODE_DIR/app/main.py" ]; then
  echo "Plateful: code from $CODE_DIR ($(cat "$CODE_DIR/VERSION" 2>/dev/null || echo '?'))"
  if ! cmp -s "$CODE_DIR/requirements.txt" /app/requirements.txt; then
    echo "WARNING: requirements.txt in $CODE_DIR differs from the image. Rebuild the image." >&2
  fi
  # the signal file must exist at start: uvicorn only reacts to changes, not to the first creation
  mkdir -p "$CODE_DIR/.reload" 2>/dev/null || true
  [ -f "$CODE_DIR/.reload/stamp.py" ] || echo "# Reload-Signal" > "$CODE_DIR/.reload/stamp.py" 2>/dev/null || true
  cd "$CODE_DIR"
  export CODE_DIR
  # only watch the signal, not app/: otherwise uvicorn reloads in the middle of copying
  exec uvicorn app.main:app $ARGS --reload --reload-dir "$CODE_DIR/.reload"
fi

echo "Plateful: built-in code (${PLATEFUL_VERSION:-dev})"
exec uvicorn app.main:app $ARGS
