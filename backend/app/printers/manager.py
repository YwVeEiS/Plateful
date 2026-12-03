"""Hält je Drucker eine Verbindung (Adapter), verteilt den Zustand über den Live-Kanal
und meldet Zustandswechsel an die Warteschlange."""
from __future__ import annotations

import asyncio
import json
import logging
import time

from .. import db
from ..live import hub
from .bambu import BambuAdapter
from .base import Adapter
from .moonraker import MoonrakerAdapter
from .prusalink import PrusaLinkAdapter

log = logging.getLogger("plateful.printers")

ADAPTERS = {"moonraker": MoonrakerAdapter, "bambu": BambuAdapter, "prusalink": PrusaLinkAdapter}
BROADCAST_EVERY = 1.0


def load_row(conn, printer_id: int) -> dict | None:
    r = db.row(conn.execute("SELECT * FROM printers WHERE id = ?", (printer_id,)))
    if r:
        r["settings"] = json.loads(r["settings"] or "{}")
    return r


class Manager:
    def __init__(self) -> None:
        self.adapters: dict[int, Adapter] = {}
        self.rows: dict[int, dict] = {}
        self._last_sent: dict[int, float] = {}
        self._pending: set[int] = set()
        self.listeners: list = []   # async fn(printer_id, old_state, new_state)
        self.tool_listeners: list = []  # async fn(printer_id, tools), wenn sich Spulen ändern
        self.spool_links: dict[int, dict[int, int]] = {}  # Drucker → Werkzeug → Spoolman-Spule (von spools.py)
        self._prev: dict[int, dict] = {}
        self._tool_sig: dict[int, tuple] = {}

    async def start(self) -> None:
        conn = db.connect()
        try:
            ids = [r["id"] for r in conn.execute("SELECT id FROM printers ORDER BY sort, id")]
            rows = [load_row(conn, i) for i in ids]
        finally:
            conn.close()
        for r in rows:
            await self._spawn(r)

    async def stop(self) -> None:
        for a in list(self.adapters.values()):
            await a.stop()
        self.adapters.clear()

    async def _spawn(self, row: dict) -> None:
        cls = ADAPTERS.get(row["protocol"])
        if not cls:
            return
        self.rows[row["id"]] = row
        a = cls(row, self._on_change)
        self.adapters[row["id"]] = a
        try:
            await a.start()
        except Exception:  # noqa: BLE001
            log.exception("Drucker %s startet nicht", row["id"])

    async def reload(self, printer_id: int) -> None:
        """Nach Anlegen/Ändern/Löschen: Verbindung neu aufbauen."""
        old = self.adapters.pop(printer_id, None)
        if old:
            await old.stop()
        conn = db.connect()
        try:
            row = load_row(conn, printer_id)
        finally:
            conn.close()
        if row:
            await self._spawn(row)
        else:
            self.rows.pop(printer_id, None)
            await hub.broadcast({"type": "printer_removed", "id": printer_id})

    def update_settings(self, printer_id: int, settings: dict) -> None:
        if printer_id in self.rows:
            self.rows[printer_id]["settings"] = settings

    # --- Zustand nach außen ------------------------------------------------------------
    def public(self, printer_id: int) -> dict | None:
        row = self.rows.get(printer_id)
        if not row:
            return None
        a = self.adapters.get(printer_id)
        state = dict(a.state) if a else {}
        links = self.spool_links.get(printer_id) or {}
        if links and state.get("tools"):
            # Spule je Werkzeug: beim U1 meldet der Drucker sie selbst, sonst die Zuordnung aus spools.py
            state["tools"] = [{**t, "spool_id": t.get("spool_id") or links.get(t["index"])} for t in state["tools"]]
        settings = row.get("settings") or {}
        plate_clear = True
        if state.get("status") == "finished":
            plate_clear = settings.get("cleared") == state.get("job_file")
        return {
            "id": row["id"], "name": row["name"], "model": row["model"], "protocol": row["protocol"],
            "host": row["host"], "serial": row.get("serial"), "has_access_code": bool(row.get("access_code")),
            "settings": {k: v for k, v in settings.items() if k not in ("cleared", "cameras", "spools")},
            "plate_clear": plate_clear,
            "cameras": self.cameras(printer_id),
            "state": state,
        }

    def cameras(self, printer_id: int) -> list[dict]:
        """Kameras des Druckers: eingebaute („main“) und zusätzliche aus den Einstellungen."""
        out = []
        a = self.adapters.get(printer_id)
        if a and a.camera():
            out.append({"id": "main", "name": ""})
        for i, c in enumerate((self.rows.get(printer_id, {}).get("settings") or {}).get("cameras") or []):
            out.append({"id": str(i + 1), "name": c.get("name") or ""})
        return out

    def camera_source(self, printer_id: int, cam: str) -> dict | None:
        a = self.adapters.get(printer_id)
        if not a:
            return None
        if cam == "main":
            return a.camera()
        extra = (self.rows.get(printer_id, {}).get("settings") or {}).get("cameras") or []
        if cam.isdigit() and 1 <= int(cam) <= len(extra):
            c = extra[int(cam) - 1]
            return {"kind": c.get("kind", "mjpeg"), "url": c["url"]}
        return None

    def all_public(self) -> list[dict]:
        out = [self.public(i) for i in sorted(self.rows, key=lambda i: (self.rows[i].get("sort", 0), i))]
        return [p for p in out if p]

    async def _on_change(self, printer_id: int) -> None:
        a = self.adapters.get(printer_id)
        if a:
            prev = self._prev.get(printer_id) or {}
            cur = a.state
            if prev.get("status") != cur.get("status") or prev.get("job_file") != cur.get("job_file"):
                for fn in self.listeners:
                    try:
                        await fn(printer_id, prev, cur)
                    except Exception:  # noqa: BLE001
                        log.exception("Warteschlange: Fehler bei Zustandswechsel")
            self._prev[printer_id] = dict(cur)
            sig = tuple((t.get("type"), t.get("color"), t.get("uuid"), t.get("card_uid"), t.get("spool_id"),
                         t.get("remain")) for t in cur.get("tools") or [])
            if sig != self._tool_sig.get(printer_id):
                self._tool_sig[printer_id] = sig
                for fn in self.tool_listeners:
                    try:
                        await fn(printer_id, cur.get("tools") or [])
                    except Exception:  # noqa: BLE001
                        log.exception("Spulen: Fehler bei Werkzeugwechsel")
        # gedrosselt senden (Temperaturen ändern sich ständig)
        now = time.monotonic()
        wait = BROADCAST_EVERY - (now - self._last_sent.get(printer_id, 0))
        if wait > 0:
            if printer_id not in self._pending:
                self._pending.add(printer_id)
                asyncio.get_running_loop().call_later(wait, lambda: asyncio.ensure_future(self._send(printer_id)))
            return
        await self._send(printer_id)

    async def _send(self, printer_id: int) -> None:
        self._pending.discard(printer_id)
        self._last_sent[printer_id] = time.monotonic()
        p = self.public(printer_id)
        if p:
            await hub.broadcast({"type": "printer", "printer": p})


manager = Manager()
