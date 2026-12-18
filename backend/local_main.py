"""Entry point for the local mode of the apps: desktop (packed with PyInstaller, see apps/tauri/local/) and
Android (Python through the bundled glibc loader, see apps/android/).

The app sets the environment (DATA_DIR, STATIC_DIR, ORCA_BIN, ORCA_PROFILES, PLATEFUL_LOCAL_KEY,
PLATEFUL_LOCAL_PORT, PLATEFUL_PARENT_PID, on Android also ORCA_PREFIX and PLATEFUL_RESOLV) and starts
this program. It listens on 127.0.0.1 only
and exits as soon as the app is no longer running.
"""

import os
import sys
import threading
import time


def watch_parent(pid: int) -> None:
    """If the app ends (also by crashing), the backend shouldn't keep running orphaned."""
    while True:
        time.sleep(2)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            os._exit(0)
        except PermissionError:
            pass
        except OSError:
            # Windows: os.kill(pid, 0) doesn't end the process, but doesn't check anything reliable either
            if os.name == "nt":
                return
            os._exit(0)


def main() -> None:
    os.environ.setdefault("CODE_DIR", "/nonexistent")
    port = int(os.environ.get("PLATEFUL_LOCAL_PORT", "0") or 0)
    if not port or not os.environ.get("PLATEFUL_LOCAL_KEY"):
        sys.exit("PLATEFUL_LOCAL_PORT and PLATEFUL_LOCAL_KEY are missing (only meant to be started by the app)")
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
