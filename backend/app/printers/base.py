"""Gemeinsame Form für alle Drucker-Anbindungen.

Jeder Adapter hält eine Verbindung zum Drucker und liefert einen einheitlichen Zustand:

    status     offline | idle | preparing | printing | paused | finished | error
    stage      Schritt vor dem Druck (heating_bed, leveling, …) oder None
    progress   0..1 oder None
    remaining  Restzeit in Sekunden oder None
    layer, layers, job_file, job_name
    temps      {"nozzle": [{"cur", "target"}], "bed": {...}, "chamber": {...}}
    tools      [{"index", "label", "type", "sub_type", "vendor", "color", "loaded", "empty", "remain", "bambu_id"}]
    error      Klartext-Schlüssel oder Meldung des Druckers
    light      Bauraum-Licht an/aus oder None (unbekannt)
    speed      Geschwindigkeitsstufe 1..4 (leise, normal, sport, turbo) oder None
    fans       {"part": 0..1, "aux": …, "chamber": …} je nach Drucker
    active_tool  index des Werkzeugs bzw. AMS-Fachs, das gerade druckt (oder None)
"""
from __future__ import annotations

import time
from typing import Awaitable, Callable

STATUSES = ("offline", "idle", "preparing", "printing", "paused", "finished", "error")


class PrinterError(Exception):
    def __init__(self, code: str, detail: str = "", **extra):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.extra = extra


def empty_state() -> dict:
    return {"status": "offline", "stage": None, "progress": None, "remaining": None, "elapsed": None,
            "layer": None, "layers": None, "job_file": None, "job_name": None,
            "temps": {}, "tools": [], "error": None, "message": None, "updated": None,
            "light": None, "speed": None, "fans": {}, "active_tool": None,
            "nozzle": None}  # what the printer reports: {"diameter": "0.4", "type": "hardened_steel" | None}


# Geschwindigkeitsstufen wie bei Bambu (Prozent der normalen Geschwindigkeit)
SPEED_LEVELS = {1: 50, 2: 100, 3: 124, 4: 166}
BUSY = ("printing", "paused", "preparing")


class Adapter:
    protocol = ""

    def __init__(self, printer: dict, on_change: Callable[[int], Awaitable[None]]) -> None:
        self.printer = printer
        self.on_change = on_change
        self.state = empty_state()

    @property
    def id(self) -> int:
        return self.printer["id"]

    async def start(self) -> None:  # Verbindung aufbauen, Schleife starten
        raise NotImplementedError

    async def stop(self) -> None:
        raise NotImplementedError

    async def _changed(self, new: dict) -> None:
        new["updated"] = time.time()
        old = self.state
        self.state = new
        keys = [k for k in new if k != "updated"]
        if any(old.get(k) != new.get(k) for k in keys):
            await self.on_change(self.id)

    # --- Aktionen --------------------------------------------------------------
    async def send_job(self, path, remote_name: str, mapping: list[int], start: bool, options: dict) -> str:
        """Datei übertragen und (falls start) drucken. mapping[i] = Werkzeug/Slot für Filament i (-1 = unbenutzt).
        Gibt den Dateinamen zurück, unter dem der Drucker den Auftrag meldet."""
        raise NotImplementedError

    async def command(self, action: str) -> None:  # pause | resume | cancel
        raise NotImplementedError

    async def control(self, kind: str, args: dict) -> None:
        """Steuerbefehl: light{on}, temp{heater, index, target}, speed{level}, fan{name, speed},
        home{}, move{axis, dist}, filament{action, tool}, gcode{script}, macro{name}."""
        raise PrinterError("not_supported")

    async def link_spool(self, index: int, spool_id: int | None) -> None:
        """Spule am Drucker verknüpfen (nur wo der Drucker selbst bucht, z. B. U1 mit SpoolLink)."""
        return None

    async def macros(self) -> list[dict]:
        return []

    # --- Zeitraffer (Dateien auf dem Drucker) ---
    async def timelapses(self) -> list[dict]:
        """[{"name", "size", "modified" (Unix-Zeit), "thumb": Name des Vorschaubilds oder None}]"""
        raise PrinterError("not_supported")

    async def timelapse_fetch(self, name: str, dest) -> None:
        """Video nach `dest` (Path) laden."""
        raise PrinterError("not_supported")

    async def timelapse_thumb(self, thumb: str) -> bytes | None:
        return None

    async def timelapse_delete(self, name: str, thumb: str | None) -> None:
        raise PrinterError("not_supported")

    async def console(self) -> list[dict]:
        """Letzte Zeilen der Konsole: [{"time", "type": command|response, "text"}]."""
        return []

    def camera(self) -> dict | None:
        """Eingebaute Kamera: {"kind": "snapshot"|"bambu", ...} oder None."""
        return None

    def ensure_idle(self) -> None:
        if self.state["status"] in BUSY:
            raise PrinterError("printer_busy")
        if self.state["status"] == "offline":
            raise PrinterError("printer_offline")

    def check_ready(self, mapping: list[int]) -> None:
        """Vor dem Start: ist der Drucker frei, sind die Werkzeuge geladen? Wirft PrinterError."""
        st = self.state["status"]
        if st == "offline":
            raise PrinterError("printer_offline")
        if st in ("printing", "preparing", "paused"):
            raise PrinterError("printer_busy")
        if st == "error" and self.state.get("error") not in (None, ""):
            raise PrinterError("printer_error", str(self.state.get("error")))
