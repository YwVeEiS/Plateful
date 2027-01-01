"""Common shape for all printer connections.

Each adapter holds a connection to the printer and delivers a uniform state (types.PrinterState, the tools are
types.Tool):

    status     offline | idle | preparing | printing | paused | finished | error
    stage      step before the print (heating_bed, leveling, …) or None
    progress   0..1 or None
    remaining  remaining time in seconds or None
    layer, layers, job_file, job_name
    temps      {"nozzle": [{"cur", "target"}], "bed": {...}, "chamber": {...}}
    tools      [{"index", "label", "type", "sub_type", "vendor", "color", "loaded", "empty", "remain", "bambu_id"}]
    error      plain-text key or message from the printer
    light      chamber light on/off or None (unknown)
    speed      speed level 1..4 (silent, normal, sport, turbo) or None
    fans       {"part": 0..1, "aux": …, "chamber": …} depending on the printer
    active_tool  index of the tool or AMS slot that is printing right now (or None)
    skipped_objects  ids of the objects the printer skips in this print, current_object  the one printing now
"""

from __future__ import annotations

import json
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from .. import db
from . import slots
from .types import JSON, Camera, Capabilities, JobOptions, PrinterState, Tool

# called with the printer id whenever the state changed (Manager._on_change)
OnChange = Callable[[int], Awaitable[None]]

STATUSES = ("offline", "idle", "preparing", "printing", "paused", "finished", "error")


class PrinterError(Exception):
    def __init__(self, code: str, detail: str = "", **extra: Any) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.extra = extra


def empty_state() -> PrinterState:
    return {
        "status": "offline",
        "stage": None,
        "progress": None,
        "remaining": None,
        "elapsed": None,
        "layer": None,
        "layers": None,
        "job_file": None,
        "job_name": None,
        "temps": {},
        "tools": [],
        "error": None,
        "message": None,
        "updated": None,
        "light": None,
        "speed": None,
        "fans": {},
        "active_tool": None,
        "skipped_objects": [],
        "current_object": None,
        "nozzle": None,  # what the printer reports: {"diameter": "0.4", "type": "hardened_steel" | None}
        "changer": None,
    }  # filament changer Plateful reads itself where it isn't the printer's own: "qidi_box"


# What a kind of printer can do, so code outside printers/ asks for a capability instead of a protocol or model.
# Each adapter overrides the defaults in CAPS (before the printer is connected) and in capabilities() (what the
# connected printer reports). The model's own (bed size, G-code flavor, …) come from catalog.capabilities();
# manager.capabilities_for() puts both together, /api/printers and /api/catalog deliver them.
CAPABILITIES: Capabilities = {
    "can_remap": False,  # takes another filament → slot assignment at the start, without new G-code
    "bed_level_option": False,  # start option: level the bed (switch when preparing a print)
    "timelapse_option": False,  # start option: record a timelapse
    "timelapse_default": True,  # records a timelapse unless the job switches it off (Bambu: only when switched on)
    "manual_lanes": False,  # filament lanes can be set by hand (Klipper with a changer Klipper doesn't report)
    "filament_system": None,  # "ams" | "toolchanger" | "qidi_box" | None
    "skip_objects": None,  # skip objects of a running print: "ids" | "defined" (once the G-code defined them)
    # controls the printer page offers (control() of the adapter):
    "temp_control": False,  # set target temperatures
    "fan_control": None,  # set fan speeds: "always" | "printing" (only during a print)
    "speed_levels": 0,  # speed levels offered during a print (SPEED_LEVELS 1 … n), 0 = none
    "jog": False,  # move the axes and home
    "gcode_console": None,  # send G-code: "log" (with the printer's answers, console()) | "send" (no answers)
    "macros": False,  # list and run the printer's macros (macros())
    "filament_load": False,  # load the filament of a slot
    "filament_unload": None,  # "slot" (unload a slot) | "current" (unload whatever is loaded)
    "timelapses": False,  # the printer keeps timelapse videos (timelapses(), timelapse_fetch(), …)
    "filament_autoload": False,  # loads the filament of an unloaded tool by itself before the start (load_tool())
    "filament_swap": None,  # more colours than slots, spool swapped during the print: "live" (a free slot can be
    # swapped while printing, AMS) | "pause" (only in the pause, toolchanger) | None (not offered)
    "experimental": None,  # support is still experimental: key of the note in the frontend ("anycubic" | "qidi")
}

# Speed levels as on Bambu (percent of normal speed)
SPEED_LEVELS = {1: 50, 2: 100, 3: 124, 4: 166}
BUSY = ("printing", "paused", "preparing")


class Adapter:
    protocol = ""
    CAPS: Capabilities = {}  # this kind of printer's values that differ from CAPABILITIES

    @classmethod
    def static_capabilities(cls, printer: JSON) -> Capabilities:
        """Capabilities from the printer's settings alone (protocol, model), before it's connected."""
        return {**CAPABILITIES, **cls.CAPS}

    def capabilities(self, printer: JSON | None = None) -> Capabilities:
        """Capabilities of the connected printer: the static ones plus what it reported (e.g. a QIDI Box).
        `printer`: the settings to take the static ones from, if not the current (e.g. a model being changed)."""
        return self.static_capabilities(printer or self.printer)

    def __init__(self, printer: JSON, on_change: OnChange) -> None:
        self.printer = printer
        self.on_change = on_change
        self.state = empty_state()
        self.reported_tools: list[Tool] = []  # tools as the printer reports them, before the entries from slots.py
        self.loading: int | None = None  # tool being loaded before a start (load_tool()): the printer is busy

    @property
    def id(self) -> int:
        printer_id: int = self.printer["id"]
        return printer_id

    async def start(self) -> None:  # connect, start the loop
        raise NotImplementedError

    async def stop(self) -> None:
        raise NotImplementedError

    async def _changed(self, new: PrinterState) -> None:
        new["updated"] = time.time()
        self.reported_tools = new.get("tools") or []
        new["tools"] = self.apply_slots(self.reported_tools)
        old = self.state
        self.state = new
        keys = [k for k in new if k != "updated"]
        if any(old.get(k) != new.get(k) for k in keys):
            await self.on_change(self.id)

    def apply_slots(self, tools: list[Tool]) -> list[Tool]:
        """Apply the filament set by hand (slots.py); drop entries the printer contradicts and save that."""
        settings = self.printer.get("settings")
        if not isinstance(settings, dict) or not settings.get("slots"):
            return tools
        tools, kept, changed = slots.reconcile(tools, settings["slots"])
        if changed:
            settings["slots"] = kept
            conn = db.connect()
            try:
                conn.execute(
                    "UPDATE printers SET settings = json_set(settings, '$.slots', json(?)) WHERE id = ?",
                    (json.dumps(kept), self.id),
                )
                conn.commit()
            finally:
                conn.close()
        return tools

    async def refresh_slots(self) -> None:
        """After the entries changed: apply them to the current state right away."""
        await self._changed({**self.state, "tools": self.reported_tools})

    async def set_filament(self, index: int, entry: JSON, info: JSON) -> None:
        """Write the filament of a slot to the printer (entry from slots.py, info: temp_min/max, bambu_id)."""
        raise PrinterError("not_supported")

    # --- Aktionen --------------------------------------------------------------
    async def send_job(self, path: Path, remote_name: str, mapping: list[int], start: bool, options: JobOptions) -> str:
        """Transfer the file and (if start) print. mapping[i] = tool/slot for filament i (-1 = unused).
        Returns the file name under which the printer reports the job."""
        raise NotImplementedError

    async def command(self, action: str) -> None:  # pause | resume | cancel
        raise NotImplementedError

    async def control(self, kind: str, args: JSON) -> None:
        """Steuerbefehl: light{on}, temp{heater, index, target}, speed{level}, fan{name, speed},
        home{}, move{axis, dist}, filament{action, tool}, gcode{script}, macro{name}."""
        raise PrinterError("not_supported")

    async def skip_objects(self, ids: list[str]) -> None:
        """Skip objects of the running print (ids from engine/objects.py)."""
        raise PrinterError("not_supported")

    def printer_objects(self) -> list[JSON]:
        """Objects of the running print as the printer knows them (Klipper), else empty: then the slice's."""
        return []

    async def macros(self) -> list[JSON]:
        return []

    # --- Timelapse (files on the printer) ---
    async def timelapses(self) -> list[JSON]:
        """[{"name", "size", "modified" (Unix time), "thumb": name of the preview image or None}]"""
        raise PrinterError("not_supported")

    async def timelapse_fetch(self, name: str, dest: Path) -> None:
        """Download a video to `dest` (Path)."""
        raise PrinterError("not_supported")

    async def timelapse_thumb(self, thumb: str) -> bytes | None:
        return None

    async def timelapse_delete(self, name: str, thumb: str | None) -> None:
        raise PrinterError("not_supported")

    async def console(self) -> list[JSON]:
        """Last lines of the console: [{"time", "type": command|response, "text"}]."""
        return []

    def camera(self) -> Camera | None:
        """Built-in camera: {"kind": "snapshot"|"bambu", ...} or None."""
        return None

    def ensure_idle(self) -> None:
        if self.state["status"] in BUSY or self.loading is not None:
            raise PrinterError("printer_busy")
        if self.state["status"] == "offline":
            raise PrinterError("printer_offline")

    def check_mapping(self, mapping: list[int]) -> None:
        """Before starting: can the printer take this filament → slot assignment? mapping[i] = slot for
        filament i (-1 = unused). Raises PrinterError; every printer that can switch slots allows any."""

    async def settings_changed(self) -> None:
        """A printer setting the state depends on changed (e.g. the lanes): evaluate the state again."""

    def loadable(self, mapping: list[int]) -> list[int]:
        """Tools of the mapping that aren't loaded but that the printer can load by itself before the start
        (load_tool()), each once, in mapping order. Empty for printers that can't."""
        return []

    async def load_tool(self, tool: int) -> None:
        """Load the filament of a tool before a start; returns once it's loaded, raises PrinterError otherwise
        (load_failed, load_timeout, …). Sets self.loading while it runs."""
        raise PrinterError("not_supported")

    def check_ready(self, mapping: list[int], autoload: bool = False) -> None:
        """Before starting: is the printer free, are the tools loaded? Raises PrinterError.
        autoload: tools the printer loads before the start (loadable()) count as ready."""
        st = self.state["status"]
        if st == "offline":
            raise PrinterError("printer_offline")
        if st in ("printing", "preparing", "paused") or self.loading is not None:
            raise PrinterError("printer_busy")
        if st == "error" and self.state.get("error") not in (None, ""):
            raise PrinterError("printer_error", str(self.state.get("error")))
