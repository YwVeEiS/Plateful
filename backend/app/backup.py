"""Tägliche Sicherung der Datenbank und Aufräumen abgelaufener Sitzungen."""
import logging
import sqlite3
import threading
from datetime import date

from . import config, db
from .auth import iso, now_utc

log = logging.getLogger("plateful.backup")


def backup_now() -> str:
    """Konsistente Kopie per SQLite-Backup-API (auch während Schreibzugriffen sicher)."""
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    target = config.BACKUP_DIR / f"plateful-{date.today():%Y-%m-%d}.db"
    tmp = target.with_suffix(".db.tmp")
    src = db.connect()
    try:
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close()
        tmp.replace(target)
    finally:
        src.close()
    prune()
    return str(target)


def prune() -> None:
    files = sorted(config.BACKUP_DIR.glob("plateful-????-??-??.db"))
    for old in files[: max(0, len(files) - config.BACKUP_KEEP)]:
        old.unlink(missing_ok=True)


def daily_job() -> None:
    target = config.BACKUP_DIR / f"plateful-{date.today():%Y-%m-%d}.db"
    if not target.exists():
        log.info("Sicherung erstellt: %s", backup_now())
    conn = db.connect()
    try:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (iso(now_utc()),))
        conn.execute("DELETE FROM password_resets WHERE expires_at < ?", (iso(now_utc()),))
    finally:
        conn.close()


class Scheduler:
    """Prüft stündlich, ob die heutige Sicherung schon existiert."""

    def __init__(self, interval: float = 3600):
        self.interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="plateful-backup", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        if self._stop.wait(30):  # Start nicht bremsen
            return
        while True:
            try:
                daily_job()
            except Exception:  # noqa: BLE001 – Sicherung darf die App nie beenden
                log.exception("Sicherung fehlgeschlagen")
            if self._stop.wait(self.interval):
                return
