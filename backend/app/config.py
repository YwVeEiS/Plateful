"""Einstellungen aus Umgebungsvariablen."""
import json
import os
from pathlib import Path


def _prefix(raw: str) -> list[str]:
    if not raw.strip():
        return []
    v = json.loads(raw)
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ValueError("ORCA_PREFIX muss eine JSON-Liste aus Texten sein")
    return v


DATA_DIR = Path(os.environ.get("DATA_DIR", "/data")).resolve()
DB_PATH = DATA_DIR / "plateful.db"
BACKUP_DIR = DATA_DIR / "backups"
BACKUP_KEEP = int(os.environ.get("BACKUP_KEEP", "14"))

# Optional: Admin-Konto beim ersten Start anlegen (sonst über den Einrichtungsassistenten)
ADMIN_USER = os.environ.get("ADMIN_USER", "").strip()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

SESSION_COOKIE = "plateful_session"
SESSION_DAYS = int(os.environ.get("SESSION_DAYS", "90"))

# Header, den jede schreibende API-Anfrage tragen muss (Schutz gegen fremde Formulare)
CSRF_HEADER = "x-plateful"

# Für Entwicklung: gebaute WebApp direkt vom Backend ausliefern (im Betrieb macht das nginx)
STATIC_DIR = Path(os.environ["STATIC_DIR"]) if os.environ.get("STATIC_DIR") else None

# Lokaler Modus (Desktop-App startet das Backend selbst, nur auf 127.0.0.1): die App meldet sich mit diesem
# Schlüssel an (GET /api/auth/local), fremde Host-Namen werden abgewiesen (DNS-Rebinding)
LOCAL_KEY = os.environ.get("PLATEFUL_LOCAL_KEY", "")
LOCAL_PORT = int(os.environ.get("PLATEFUL_LOCAL_PORT", "0") or 0)
# Prozess der App: endet sie, beendet sich das Backend auch
PARENT_PID = int(os.environ.get("PLATEFUL_PARENT_PID", "0") or 0)

# Slicer-Engine (Snapmaker Orca, im Image unter /opt/orca)
ORCA_BIN = os.environ.get("ORCA_BIN", "/opt/orca/AppRun")
# Programme vor Orca im Aufruf, als JSON-Liste. Die Android-App startet Orca über den mitgelieferten
# glibc-Loader: ["…/libold.so", "--library-path", "…/o"] (apps/android/README.md)
ORCA_PREFIX = _prefix(os.environ.get("ORCA_PREFIX", ""))
ORCA_PROFILES = os.environ.get("ORCA_PROFILES", "/opt/orca/resources/profiles")
ORCA_VERSION = os.environ.get("ORCA_VERSION", "")
SLICE_PARALLEL = int(os.environ.get("SLICE_PARALLEL", "2"))
SLICE_TIMEOUT = int(os.environ.get("SLICE_TIMEOUT", "900"))

# Ablage: hochgeladene Modelle und Slice-Ergebnisse
FILES_DIR = DATA_DIR / "files"
SLICES_DIR = DATA_DIR / "slices"
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "1024"))
