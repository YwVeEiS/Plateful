"""Settings from environment variables."""

import json
import os
from pathlib import Path


def _prefix(raw: str) -> list[str]:
    if not raw.strip():
        return []
    v = json.loads(raw)
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ValueError("ORCA_PREFIX must be a JSON list of strings")
    return v


DATA_DIR = Path(os.environ.get("DATA_DIR", "/data")).resolve()
DB_PATH = DATA_DIR / "plateful.db"
BACKUP_DIR = DATA_DIR / "backups"
BACKUP_KEEP = int(os.environ.get("BACKUP_KEEP", "14"))

# Optional: create an admin account on first start (otherwise through the setup wizard)
ADMIN_USER = os.environ.get("ADMIN_USER", "").strip()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

SESSION_COOKIE = "plateful_session"
SESSION_DAYS = int(os.environ.get("SESSION_DAYS", "90"))

# Header every writing API request must carry (protection against foreign forms)
CSRF_HEADER = "x-plateful"

# For development: serve the built web app directly from the backend (nginx does this in production)
STATIC_DIR = Path(os.environ["STATIC_DIR"]) if os.environ.get("STATIC_DIR") else None

# Local mode (the desktop app starts the backend itself, on 127.0.0.1 only): the app signs in with this
# key (GET /api/auth/local), foreign host names are rejected (DNS rebinding)
LOCAL_KEY = os.environ.get("PLATEFUL_LOCAL_KEY", "")
LOCAL_PORT = int(os.environ.get("PLATEFUL_LOCAL_PORT", "0") or 0)
# Process of the app: when it ends, the backend ends too
PARENT_PID = int(os.environ.get("PLATEFUL_PARENT_PID", "0") or 0)

# Slicer engine (Snapmaker Orca, in the image under /opt/orca)
ORCA_BIN = os.environ.get("ORCA_BIN", "/opt/orca/AppRun")
# Programs before Orca in the command line, as a JSON list. The Android app starts Orca through the bundled
# glibc-Loader: ["…/libold.so", "--library-path", "…/o"] (apps/android/README.md)
ORCA_PREFIX = _prefix(os.environ.get("ORCA_PREFIX", ""))
ORCA_PROFILES = os.environ.get("ORCA_PROFILES", "/opt/orca/resources/profiles")
# Orca's test models (3DBenchy …), in every Orca installation next to the profiles
ORCA_MODELS = os.environ.get("ORCA_MODELS") or str(Path(ORCA_PROFILES).parent / "handy_models")
ORCA_VERSION = os.environ.get("ORCA_VERSION", "")
SLICE_PARALLEL = int(os.environ.get("SLICE_PARALLEL", "2"))
SLICE_TIMEOUT = int(os.environ.get("SLICE_TIMEOUT", "900"))

# Storage: uploaded models and slice results
FILES_DIR = DATA_DIR / "files"
SLICES_DIR = DATA_DIR / "slices"
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "1024"))
