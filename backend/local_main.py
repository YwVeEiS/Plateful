"""Startpunkt für den lokalen Modus der Apps: Desktop (gepackt mit PyInstaller, siehe apps/tauri/local/) und
Android (Python über den mitgelieferten glibc-Loader, siehe apps/android/).

Die App setzt die Umgebung (DATA_DIR, STATIC_DIR, ORCA_BIN, ORCA_PROFILES, PLATEFUL_LOCAL_KEY,
PLATEFUL_LOCAL_PORT, PLATEFUL_PARENT_PID, unter Android auch ORCA_PREFIX und PLATEFUL_RESOLV) und startet
dieses Programm. Es lauscht nur auf 127.0.0.1
und beendet sich, sobald die App nicht mehr läuft.
"""
import os
import sys
import threading
import time


def watch_parent(pid: int) -> None:
    """Endet die App (auch durch Absturz), soll das Backend nicht verwaist weiterlaufen."""
    while True:
        time.sleep(2)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            os._exit(0)
        except PermissionError:
            pass
        except OSError:
            # Windows: os.kill(pid, 0) beendet den Prozess nicht, prüft aber auch nichts Verlässliches
            if os.name == "nt":
                return
            os._exit(0)


def main() -> None:
    os.environ.setdefault("CODE_DIR", "/nonexistent")
    port = int(os.environ.get("PLATEFUL_LOCAL_PORT", "0") or 0)
    if not port or not os.environ.get("PLATEFUL_LOCAL_KEY"):
        sys.exit("PLATEFUL_LOCAL_PORT und PLATEFUL_LOCAL_KEY fehlen (nur für den Start durch die App gedacht)")
    parent = int(os.environ.get("PLATEFUL_PARENT_PID", "0") or 0)
    if parent and os.name != "nt":
        threading.Thread(target=watch_parent, args=(parent,), daemon=True).start()

    from app import android_dns

    android_dns.install_from_env()

    import uvicorn
    from app.main import app

    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", ws="websockets-sansio")


if __name__ == "__main__":
    main()
