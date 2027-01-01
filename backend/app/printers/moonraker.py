"""Klipper printers over Moonraker. The Snapmaker U1 gets tool mapping and RFID filament,
every other Klipper printer starts with Moonraker's normal print start (`/printer/print/start`).

State: pushed over Moonraker's WebSocket (`printer.objects.subscribe`, then `notify_status_update`
with the changed fields), so a change arrives within Moonraker's batching (~0.25 s). The subscribe
answer is a full snapshot: after every (re)connect the cache starts from scratch. If the socket is
not available or drops, HTTP polling (every 2 s while printing, else 5 s) takes over and the socket is
tried again with a growing backoff. Actions, files, discovery and metadata stay on HTTP.
Tools and loaded filament come from `print_task_config` (U1, RFID), the load state from
`filament_feed left|right`.
A QIDI Box (qidibox.py, experimental) is read from Klipper's `save_variables`: its lanes become the tools and
the lane of each filament is set with SAVE_VARIABLE right before the normal print start.
Print start on the U1 with `SDCARD_PRINT_FILE_WITH_PARAMETERS … MAP_TABLE=[[filament, tool], …]`:
the printer distributes the colours to the tools itself (like `ams_mapping` on Bambu).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import websockets

from ..background import LogThrottle, stop_task
from . import qidibox, slots
from .base import SPEED_LEVELS, Adapter, OnChange, PrinterError, empty_state
from .types import JSON, Camera, Capabilities, JobOptions, PrinterState, Refill, Status, Temps, Tool

# filament_feed of the U1 per extruder index
Feed = dict[int, JSON]

log = logging.getLogger("plateful.moonraker")
_errors = LogThrottle(log)

# The printer is off, unreachable or answered nonsense: expected, logged in one line. Anything else in the polling
# loop is a bug and also gets a (throttled) traceback.
_UNREACHABLE = (httpx.HTTPError, OSError, TimeoutError, ValueError, websockets.WebSocketException)
# A single optional query (nozzle, camera, metadata, macros, console) failed or came back in an unexpected shape
_ANSWER_ERRORS = (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError, AttributeError)

STATUS: dict[str, Status] = {
    "standby": "idle",
    "printing": "printing",
    "paused": "paused",
    "complete": "finished",
    "cancelled": "idle",
    "error": "error",
}
# Klipper objects of the state; None = all fields
OBJECTS: dict[str, list[str] | None] = {
    "print_stats": None,
    "virtual_sdcard": None,
    "display_status": None,
    "heater_bed": None,
    "webhooks": None,
    "toolhead": ["extruder", "homed_axes"],
    "gcode_move": ["speed_factor"],
    "print_task_config": None,
    "filament_detect": None,
    "filament_feed left": None,
    "filament_feed right": None,
    "temperature_sensor cavity": None,
}
HIDDEN_MACRO = re.compile(
    r"^(_|INNER_|T\d+$|SM_PRINT_|PRINT_START|PRINT_END|PRINT_PRESTART|SET_PRINT_STATS|"
    r"FEEDING_RUNOUT|CONTROL_|FEED_HANG|CANCEL_PRINT$|PAUSE$|RESUME$)"
)
TEMP_REPORT = re.compile(r"^(ok\s+)?(B|T\d?):\s*-?\d")
UPLOAD_DIR = "plateful"

# Automatic refill on the U1 (u1-klipper, print_task_config.cmd_INNER_AUTO_REPLENISH_FILAMENT):
# on runout Klipper pauses (print_stats "paused", exception module 523 / code 0 = filament runout),
# looks for a slot with the same filament, notes it in extruders_replenished[old] = new and resumes with
# action code PRINT_REPLENISHING (131). print_stats stays "paused" until the new filament is printing.
RUNOUT_MODULE, RUNOUT_CODE = 523, 0
ACTION_REPLENISHING = 131
REFILL_DECIDE_S = 45  # paused on runout with action IDLE this long: the printer found nothing, it waits for someone

# Loading an unloaded tool before the start (AUTO_FEEDING … LOAD=1 → filament_feed FEED_AUTO): the U1 homes X/Y,
# picks the tool, heats, feeds and flushes by itself and switches the heater off again; its own stages time out
# after 45 to 60 s each. Plateful waits this long for the answer, then reports load_timeout and never starts.
LOAD_TIMEOUT_S = 300
FEED_QUERY = "/printer/objects/query?filament_feed%20left&filament_feed%20right"
# feeder states of a load still running (u1-klipper filament_feed FEED_STA_LOAD_*)
LOADING_STATES = {
    "load_prepare",
    "load_homing",
    "load_picking",
    "load_heating",
    "load_feeding",
    "load_extruding",
    "load_flushing",
}

# WebSocket: retry after a failed or dropped socket, doubling up to the maximum; a socket that ran this long
# counts as good (backoff starts from the minimum again)
WS_BACKOFF_MIN, WS_BACKOFF_MAX, WS_STABLE_S = 5.0, 300.0, 60.0
WS_OPEN_TIMEOUT = 5
# keepalive: a socket that stopped answering (Wi-Fi gone, printer off without closing) is closed after about 20 s
WS_PING_INTERVAL, WS_PING_TIMEOUT = 10.0, 10.0
WS_MAX_SIZE = 16 << 20  # exclude_object polygons of a full plate can be large
KLIPPY_GONE = ("notify_klippy_disconnected", "notify_klippy_shutdown", "notify_klippy_ready")


# Moonraker webcam services whose stream_url is an MJPEG stream (https://moonraker.readthedocs.io, webcams)
MJPEG_SERVICES = {"mjpegstreamer", "mjpegstreamer-adaptive", "uv4l-mjpeg"}


def mjpeg_stream_url(cam: JSON, snapshot_url: str) -> str | None:
    """MJPEG stream of a Moonraker webcam for live viewers (the still image is only polled without one).
    camera-streamer (e.g. Snapmaker U1) announces its WebRTC address, but serves MJPEG next to the still image:
    …/snapshot.jpg → …/stream.mjpg (…/snapshot → …/stream). The relay checks the answer and falls back to polling."""
    service = (cam.get("service") or "").lower()
    stream = cam.get("stream_url") or ""
    if service in MJPEG_SERVICES and stream:
        if stream.startswith("/"):
            base = snapshot_url.split("/", 3)
            return f"{base[0]}//{base[2]}{stream}" if len(base) > 2 else None
        return stream if stream.startswith("http") else None
    if service.startswith("webrtc-camerastreamer"):
        head, _, tail = snapshot_url.rpartition("/")
        name = {"snapshot.jpg": "stream.mjpg", "snapshot": "stream"}.get(tail.split("?")[0])
        return f"{head}/{name}" if head and name else None
    return None


class _Resubscribe(Exception):
    """Klipper restarted or went away: the subscription is gone, discover again."""


def _query_string(objects: dict[str, list[str] | None]) -> str:
    return "&".join(quote(o) + ("=" + ",".join(f) if f else "") for o, f in objects.items())


def _targets(temps: object) -> object:
    """Temperatures without the current values: targets and which heaters exist."""
    if not isinstance(temps, dict):
        return temps

    def strip(v: object) -> object:
        return {**v, "cur": None} if isinstance(v, dict) else v

    return {k: [strip(x) for x in v] if isinstance(v, list) else strip(v) for k, v in temps.items()}


def _merge(cache: JSON, diff: JSON) -> None:
    """notify_status_update sends only the changed fields of each object; values replace whole fields."""
    for obj, fields in diff.items():
        if isinstance(fields, dict):
            cache.setdefault(obj, {}).update(fields)


def _rgba_to_hex(v: str | None) -> str | None:
    if not v or len(v) < 6:
        return None
    return "#" + v[:6].upper()


U1_MODEL = "snapmaker_u1"  # built-in model id (prefix): the printer detected before it's connected
U1_CAPS: Capabilities = {
    "bed_level_option": True,
    "timelapse_option": True,
    "manual_lanes": False,
    "filament_system": "toolchanger",
    "filament_swap": "pause",  # MAP_TABLE takes several filaments per tool; a parked tool keeps its filament
    "filament_autoload": True,  # an unloaded tool with filament in its feeder is loaded before the start
}


class MoonrakerAdapter(Adapter):
    protocol = "moonraker"
    CAPS = {
        "manual_lanes": True,
        "skip_objects": "defined",
        "temp_control": True,
        "fan_control": "always",
        "speed_levels": 4,
        "jog": True,
        "gcode_console": "log",
        "macros": True,
        "filament_load": True,
        "filament_unload": "slot",
        "timelapses": True,
    }

    @classmethod
    def static_capabilities(cls, printer: JSON) -> Capabilities:
        caps = super().static_capabilities(printer)
        if str(printer.get("model") or "").startswith(U1_MODEL):
            caps.update(U1_CAPS)
        return caps

    def capabilities(self, printer: JSON | None = None) -> Capabilities:
        caps = super().capabilities(printer)
        if self._u1:  # MAP_TABLE, BED_LEVEL and TIME_LAPSE_CAMERA of SDCARD_PRINT_FILE_WITH_PARAMETERS
            caps.update(U1_CAPS)
            caps["can_remap"] = True
        elif self._box:  # value_t variables (SAVE_VARIABLE) before the start
            caps.update({"can_remap": True, "filament_system": "qidi_box", "experimental": "qidi"})
        return caps

    def __init__(self, printer: JSON, on_change: OnChange) -> None:
        super().__init__(printer, on_change)
        port = printer.get("port") or 7125
        self.base = f"http://{printer['host']}:{port}"
        self.client: httpx.AsyncClient | None = None
        self.task: asyncio.Task[None] | None = None
        self._meta: dict[str, JSON] = {}
        self._fails = 0
        self._objects: list[str] | None = None
        self._printer_objects: list[JSON] = []
        self._subscribe: dict[str, list[str] | None] = dict(OBJECTS)
        self._query = _query_string(self._subscribe)
        self._status: dict[str, JSON] = {}  # last full status (WebSocket cache)
        self.link: str | None = None  # "ws" while the WebSocket delivers the state, else "http" (polling)
        self._ws_retry_at = 0.0
        self._ws_backoff = WS_BACKOFF_MIN
        self._applied_at = 0.0  # when the WebSocket state was last passed on
        self._leds: list[str] = []
        self._fans: dict[str, str] = {}  # display name → Klipper object
        self._extruders: list[str] = []
        self._wake = asyncio.Event()
        self._camera: Camera | None = None
        self._u1 = False  # Snapmaker U1: print_task_config, MAP_TABLE
        self._box = False  # QIDI Box in use (save_variables): lanes as tools, value_t mapping at the start
        self._filas: qidibox.Filas | None = None  # the QIDI printer's filament, colour and vendor lists
        self._filas_retry = 0.0  # monotonic time to fetch the lists again after a failure
        self._nozzle: str | None = None  # nozzle_diameter of [extruder] in the Klipper config
        self._paused_at: float | None = None  # since when print_stats says "paused" (automatic refill)
        self._feed: Feed = {}  # U1: filament_feed per extruder of the last state (can this tool be loaded?)
        # after a load Plateful stopped waiting for (timeout, connection lost): ends self.loading once it's true
        self._load_over: Callable[[Feed], bool] | None = None

    async def start(self) -> None:
        self.client = httpx.AsyncClient(base_url=self.base, timeout=httpx.Timeout(8, connect=4))
        self.task = asyncio.create_task(self._loop(), name=f"moonraker-{self.id}")

    async def stop(self) -> None:
        await stop_task(self.task)
        c, self.client = self.client, None
        if c is not None:
            await c.aclose()

    def _api(self) -> httpx.AsyncClient:
        if self.client is None:
            raise PrinterError("printer_offline")
        return self.client

    async def _discover(self) -> None:
        """Once per connection: which extruders, fans, lights, camera does the printer have?"""
        r = await self._api().get("/printer/objects/list")
        r.raise_for_status()
        objs = r.json()["result"]["objects"]
        self._objects = objs
        self._u1 = "print_task_config" in objs
        self._box = False
        self._filas, self._filas_retry = None, 0.0
        self._extruders = sorted(o for o in objs if re.fullmatch(r"extruder\d*", o))
        self._leds = [o for o in objs if o.split(" ")[0] in ("led", "neopixel", "dotstar")]
        self._fans = {}
        if "fan" in objs:
            self._fans["part"] = "fan"
        for o in objs:
            if o.startswith("fan_generic "):
                self._fans[o.split(" ", 1)[1].removesuffix("_fan")] = o
        try:
            c = await self._api().get("/printer/objects/query?configfile=settings")
            ext = ((c.json().get("result", {}).get("status", {}).get("configfile") or {}).get("settings") or {}).get(
                "extruder"
            ) or {}
            nd = ext.get("nozzle_diameter")
            self._nozzle = f"{float(nd):g}" if nd not in (None, "") else None
        except _ANSWER_ERRORS:
            self._nozzle = None
        extra = self._extruders + self._leds + list(self._fans.values())
        if "exclude_object" in objs:
            extra.append("exclude_object")
        if "machine_state_manager" in objs:
            extra.append("machine_state_manager")
        if "save_variables" in objs and not self._u1:
            extra.append("save_variables")  # QIDI Box: lanes and their filament
        self._subscribe = {**OBJECTS, **{o: None for o in extra}}
        self._query = _query_string(self._subscribe)
        try:
            w = await self._api().get("/server/webcams/list")
            cams = [c for c in w.json().get("result", {}).get("webcams", []) if c.get("enabled", True)]
            if cams and cams[0].get("snapshot_url"):
                url = self._abs_url(cams[0]["snapshot_url"])
                self._camera = {
                    "kind": "snapshot",
                    "url": url,
                    "stream_url": mjpeg_stream_url(cams[0], url),
                    "flip_h": cams[0].get("flip_horizontal", False),
                    "flip_v": cams[0].get("flip_vertical", False),
                    "rotation": cams[0].get("rotation", 0),
                }
        except _ANSWER_ERRORS:
            self._camera = None

    def camera(self) -> Camera | None:
        return self._camera

    def _abs_url(self, url: str) -> str:
        return f"http://{self.printer['host']}{url}" if url.startswith("/") else url

    async def _loop(self) -> None:
        while True:
            if self._objects is not None and time.monotonic() >= self._ws_retry_at:
                await self._ws_run()  # returns when the socket is gone (or never came)
            try:
                if self._objects is None:
                    await self._discover()
                    if time.monotonic() >= self._ws_retry_at:
                        continue  # printer is there: try the socket right away
                r = await self._api().get(f"/printer/objects/query?{self._query}")
                r.raise_for_status()
                status = r.json()["result"]["status"]
                await self._changed(await self._normalize(status))
                self._fails = 0
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 – printer off, network gone; the loop must keep polling
                if not isinstance(e, _UNREACHABLE):
                    _errors.exception(f"{self.id}:poll", "Klipper %s: polling", self.printer.get("host"))
                self._fails += 1
                if self._fails >= 2 and self.state["status"] != "offline":
                    log.info("Klipper %s not reachable: %s", self.printer.get("host"), e)
                    self.loading, self._load_over = None, None  # a load it lost track of ended with the printer
                    await self._changed(empty_state())
                    self._objects = None  # explore again after the restart
            # poll again right after a control command (_wake), otherwise on schedule
            try:
                await asyncio.wait_for(self._wake.wait(), self._interval())
            except TimeoutError:
                pass
            self._wake.clear()

    def _interval(self) -> float:
        busy = self.state["status"] in ("printing", "paused", "preparing")
        return 2 if busy else (5 if self._fails < 3 else 15)

    def _ws_url(self) -> str:
        return self.base.replace("http://", "ws://", 1) + "/websocket"

    async def _ws_run(self) -> None:
        """One WebSocket session: subscribe, take the snapshot, then apply the updates until it drops.
        Sets the time of the next attempt (backoff) and leaves the state to HTTP polling meanwhile."""
        started = time.monotonic()
        subscribed = False
        try:
            async with websockets.connect(
                self._ws_url(),
                open_timeout=WS_OPEN_TIMEOUT,
                ping_interval=WS_PING_INTERVAL,
                ping_timeout=WS_PING_TIMEOUT,
                close_timeout=2,
                max_size=WS_MAX_SIZE,
            ) as ws:
                await ws.send(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "method": "printer.objects.subscribe",
                            "params": {"objects": self._subscribe},
                            "id": 1,
                        }
                    )
                )
                while True:  # notifications may come before the answer
                    msg = json.loads(await asyncio.wait_for(ws.recv(), 10))
                    if msg.get("id") == 1:
                        break
                    if msg.get("method") in KLIPPY_GONE:
                        raise _Resubscribe(msg["method"])
                if "error" in msg:
                    raise PrinterError("subscribe_failed", str(msg["error"])[:200])
                self._status = msg["result"]["status"]  # full snapshot: (re)sync from scratch
                subscribed = True
                self.link = "ws"
                self._fails = 0
                log.info("Klipper %s: state over WebSocket", self.printer.get("host"))
                await self._apply(force=True)
                await self._ws_read(ws)
        except asyncio.CancelledError:
            raise
        except _Resubscribe as e:
            log.info("Klipper %s: %s, discovering again", self.printer.get("host"), e)
            self._objects = None
        except Exception as e:  # noqa: BLE001 – no socket, refused, dropped, timeout; falls back to polling
            if not isinstance(e, _UNREACHABLE):
                _errors.exception(f"{self.id}:ws", "Klipper %s: WebSocket", self.printer.get("host"))
            log.info(
                "Klipper %s: WebSocket %s: %s",
                self.printer.get("host"),
                "dropped" if subscribed else "not available",
                str(e) or type(e).__name__,
            )
        finally:
            self.link = "http"
        if subscribed and time.monotonic() - started >= WS_STABLE_S:
            self._ws_backoff = WS_BACKOFF_MIN
        if self._objects is None and subscribed:
            self._ws_retry_at = 0.0  # Klipper restarted: subscribe again as soon as it is back
        else:
            self._ws_retry_at = time.monotonic() + self._ws_backoff
            self._ws_backoff = min(self._ws_backoff * 2, WS_BACKOFF_MAX)

    async def _ws_read(self, ws: Any) -> None:
        """Apply notify_status_update as it comes. On the polling schedule the state is evaluated anyway:
        time-based parts (the refill decision) and the held back temperatures."""
        while True:
            wait = max(0.0, self._applied_at + self._interval() - time.monotonic())
            try:
                raw = await asyncio.wait_for(ws.recv(), wait)
            except TimeoutError:
                self._wake.clear()
                await self._apply(force=True)
                continue
            msg = json.loads(raw)
            method = msg.get("method")
            if method == "notify_status_update":
                params = msg.get("params") or [{}]
                _merge(self._status, params[0] or {})
                await self._apply()
            elif method in KLIPPY_GONE:
                raise _Resubscribe(method)

    async def _apply(self, force: bool = False) -> None:
        """Normalize the cached status. Klipper sends temperatures four times a second and a sensor
        flickering around .5 would change the state each time: a change of only the current temperatures
        is passed on at the polling rate (as before), everything else at once."""
        new = await self._normalize(self._status)
        if not force and self._only_temps(new):
            return
        self._applied_at = time.monotonic()
        await self._changed(new)

    def _only_temps(self, new: PrinterState) -> bool:
        if time.monotonic() - self._applied_at >= self._interval():
            return False
        if new.get("tools") != self.reported_tools:
            return False
        if any(new.get(k) != self.state.get(k) for k in new if k not in ("updated", "tools", "temps")):
            return False
        return _targets(new.get("temps")) == _targets(self.state.get("temps"))

    async def _metadata(self, filename: str) -> JSON:
        if filename not in self._meta:
            try:
                r = await self._api().get("/server/files/metadata", params={"filename": filename})
                self._meta[filename] = r.json().get("result", {}) if r.status_code == 200 else {}
            except _ANSWER_ERRORS:
                return {}
        return self._meta[filename]

    async def _normalize(self, s: JSON) -> PrinterState:
        st = empty_state()
        ps = s.get("print_stats", {})
        wh = s.get("webhooks", {})
        status = STATUS.get(ps.get("state"), "idle")
        if wh.get("state") not in (None, "ready"):
            status = "error"
            st["error"] = wh.get("state_message") or wh.get("state")
        st["status"] = status
        fname = ps.get("filename") or None
        st["job_file"] = fname
        st["job_name"] = Path(fname).stem if fname else None
        info = ps.get("info") or {}
        st["layer"] = info.get("current_layer")
        st["layers"] = info.get("total_layer")
        st["elapsed"] = round(ps.get("print_duration") or 0)
        if status in ("printing", "paused", "finished"):
            prog = s.get("virtual_sdcard", {}).get("progress")
            if prog is None:
                prog = s.get("display_status", {}).get("progress")
            st["progress"] = round(prog, 4) if prog is not None else None
            if status == "finished":
                st["progress"] = 1.0
            if fname and status != "finished":
                meta = await self._metadata(fname)
                est = meta.get("estimated_time")
                pd = ps.get("print_duration") or 0
                if est:
                    st["remaining"] = max(0, round(est - pd))
                elif prog and prog > 0.03:
                    st["remaining"] = round(pd / prog - pd)
            if status == "printing" and not (st["layer"] or 0):
                st["status"] = "preparing"
                st["stage"] = "heating"
        exc = ps.get("exception") or {}
        if status == "paused":
            st["message"] = exc.get("message") or ps.get("message") or None
        if status == "error":
            st["error"] = st["error"] or ps.get("message") or exc.get("message") or "error"

        temps: Temps = {"nozzle": [], "bed": None, "chamber": None}
        for name in self._extruders or ["extruder"]:
            e = s.get(name)
            if e:
                temps["nozzle"].append({"cur": round(e.get("temperature", 0)), "target": round(e.get("target", 0))})
        hb = s.get("heater_bed")
        if hb:
            temps["bed"] = {"cur": round(hb.get("temperature", 0)), "target": round(hb.get("target", 0))}
        cav = s.get("temperature_sensor cavity")
        if cav and cav.get("temperature") is not None:
            temps["chamber"] = {"cur": round(cav["temperature"]), "target": None}
        st["temps"] = temps
        if self._nozzle:
            st["nozzle"] = {"diameter": self._nozzle, "type": None}

        if not self._u1:
            variables = (s.get("save_variables") or {}).get("variables") or {}
            self._box = qidibox.box_count(variables) > 0
            if self._box:
                st["tools"] = qidibox.tools(variables, await self._qidi_filas())
                st["changer"] = "qidi_box"
            else:
                # any other Klipper printer: one tool per extruder or per lane set by hand, filament unknown
                st["tools"] = [
                    {
                        "index": i,
                        "label": str(i + 1),
                        "type": None,
                        "sub_type": None,
                        "vendor": None,
                        "color": None,
                        "empty": False,
                        "detected": False,
                        "loaded": None,
                        "remain": None,
                        "card_uid": None,
                        "weight": None,
                    }
                    for i in range(max(1, len(self._extruders), self._lanes()))
                ]
        ptc = s.get("print_task_config") or {}
        feed = _feed(s)
        self._feed = feed
        if self.loading is not None and self._load_over is not None and self._load_over(feed):
            self.loading, self._load_over = None, None  # a load Plateful lost track of has ended on the printer
        tools: list[Tool] = st["tools"] if not self._u1 else []
        types = ptc.get("filament_type") or [] if self._u1 else []
        cards = ((s.get("filament_detect") or {}).get("info")) or []
        for i in range((len(types) or 4) if self._u1 else 0):
            t = (types[i] if i < len(types) else "NONE") or "NONE"
            empty = t.upper() == "NONE"
            fd = feed.get(i, {})
            channel = fd.get("channel_state")
            tools.append(
                {
                    "index": i,
                    "label": str(i + 1),
                    "type": None if empty else t,
                    "sub_type": None if empty else (_at(ptc.get("filament_sub_type"), i) or None),
                    "vendor": None if empty else (_at(ptc.get("filament_vendor"), i) or None),
                    "color": None if empty else _rgba_to_hex(_at(ptc.get("filament_color_rgba"), i)),
                    "empty": empty and not fd.get("filament_detected"),
                    "detected": bool(fd.get("filament_detected")),
                    "loaded": channel == "load_finish" if channel else None,
                    "remain": None,
                    "card_uid": None if empty else _card_uid(_at(cards, i)),
                    "weight": None,
                }
            )
        st["tools"] = tools

        for led in self._leds:
            data = (s.get(led) or {}).get("color_data") or []
            st["light"] = any(v > 0.01 for px in data for v in px)
        factor = (s.get("gcode_move") or {}).get("speed_factor")
        if factor:
            pct = factor * 100
            st["speed"] = min(SPEED_LEVELS, key=lambda k: abs(SPEED_LEVELS[k] - pct))
            st["speed_percent"] = round(pct)
        st["fans"] = {k: round((s.get(o) or {}).get("speed") or 0, 2) for k, o in self._fans.items()}
        st["homed"] = (s.get("toolhead") or {}).get("homed_axes") or ""
        ex = s.get("exclude_object") or {}
        self._printer_objects = (
            [{"id": o.get("name"), "polygon": o.get("polygon") or []} for o in ex.get("objects") or [] if o.get("name")]
            if status in ("printing", "paused")
            else []
        )
        if self._printer_objects:
            st["skipped_objects"] = list(ex.get("excluded_objects") or [])
            st["current_object"] = ex.get("current_object")
        ext = (s.get("toolhead") or {}).get("extruder") or ""
        if ext in self._extruders:
            st["active_tool"] = self._extruders.index(ext)
        if self._u1:
            self._refill(st, s, ptc, feed)
        return st

    def _refill(self, st: PrinterState, s: JSON, ptc: JSON, feed: Feed) -> None:
        """U1 refills from another slot by itself: report it as printing with an info, not as a pause."""
        if st["status"] in ("printing", "paused", "preparing"):
            done = refills_done(ptc)
            if done:
                st["refills"] = done
        if st["status"] != "paused":
            self._paused_at = None
            return
        now = time.monotonic()
        if self._paused_at is None:
            self._paused_at = now
        info = refill_info(
            s.get("print_stats") or {}, s.get("machine_state_manager") or {}, ptc, feed, now - self._paused_at
        )
        if info:
            st["status"], st["stage"], st["message"], st["refill"] = "printing", "refilling", None, info

    async def _qidi_filas(self) -> qidibox.Filas:
        """The QIDI printer's filament list, fetched once per connection (again after a minute if it failed)."""
        if self._filas is None and time.monotonic() >= self._filas_retry:
            try:
                r = await self._api().get(qidibox.FILAS_URL)
                if r.status_code == 200:
                    self._filas = qidibox.parse_filas(r.text)
                else:
                    self._filas_retry = time.monotonic() + 60
            except httpx.HTTPError:
                self._filas_retry = time.monotonic() + 60
        return self._filas or {}

    def _lanes(self) -> int:
        """Filament lanes set by hand in the printer settings (filament changers Klipper doesn't report),
        0 = not set. Never on the U1 or with a QIDI Box: they report their slots themselves."""
        if self._u1 or self._box:
            return 0
        try:
            n = int((self.printer.get("settings") or {}).get("lanes") or 0)
        except (TypeError, ValueError):
            return 0
        return min(max(n, 0), 16)

    async def settings_changed(self) -> None:
        if self.link == "ws" and self._status:
            await self._apply(force=True)  # the socket only sends changes: evaluate the cache now
        else:
            self._wake.set()  # polling: query right away

    # --- Aktionen ----------------------------------------------------------------
    def check_mapping(self, mapping: list[int]) -> None:
        """Lanes set by hand: the printer gets the G-code as sliced and can't switch lanes, so filament n
        has to come from lane n. QIDI Box: any lane, but only 16 filaments (value_t0 … value_t15)."""
        if self._box:
            used = [i + 1 for i, m in enumerate(mapping) if m is not None and m >= 0]
            if any(i > qidibox.MAX_TOOLS for i in used):
                raise PrinterError("box_too_many_filaments", str(qidibox.MAX_TOOLS), max=qidibox.MAX_TOOLS)
            return
        if not self._lanes():
            return
        wrong = [i + 1 for i, m in enumerate(mapping) if m is not None and m >= 0 and m != i]
        if wrong:
            raise PrinterError("lane_order", ",".join(map(str, wrong)), filaments=wrong)

    def check_ready(self, mapping: list[int], autoload: bool = False) -> None:
        super().check_ready(mapping, autoload)
        tools = {t["index"]: t for t in self.state.get("tools", [])}
        skip = set(self.loadable(mapping)) if autoload else set()
        not_loaded = [m for m in dict.fromkeys(mapping) if m >= 0 and m in tools and tools[m].get("loaded") is False]
        not_loaded = [m for m in not_loaded if m not in skip]
        if not not_loaded:
            return
        labels = [m + 1 for m in not_loaded]
        if autoload and self._u1:  # say why the printer can't load it by itself
            feed = [self._feed.get(m) or {} for m in not_loaded]
            if any(not f.get("filament_detected") for f in feed):
                raise PrinterError("tool_no_filament", ",".join(map(str, labels)), tools=labels)
            if any(f.get("disable_auto") for f in feed):
                raise PrinterError("tool_autoload_off", ",".join(map(str, labels)), tools=labels)
        raise PrinterError("tool_not_loaded", ",".join(map(str, labels)), tools=labels)

    def loadable(self, mapping: list[int]) -> list[int]:
        """U1: tools without loaded filament whose feeder holds a spool and may load it (auto feeding on)."""
        if not self._u1 or "gcode_macro AUTO_FEEDING" not in (self._objects or []):
            return []
        tools = {t["index"]: t for t in self.state.get("tools", [])}
        return [
            m
            for m in dict.fromkeys(mapping)
            if m >= 0 and m in tools and tools[m].get("loaded") is False and _can_feed(self._feed.get(m))
        ]

    async def load_tool(self, tool: int) -> None:
        """Load the filament of a U1 tool with the printer's own routine, the same as "Load" on its screen
        (AUTO_FEEDING EXTRUDER=n LOAD=1). The answer alone doesn't prove it: the firmware returns without a word
        when the feeder is missing or auto feeding is off, so the channel has to report load_finish afterwards."""
        label = str(tool + 1)
        if tool not in self.loadable([tool]):
            raise PrinterError("load_failed", "not loadable", tool=label)
        self.ensure_idle()
        self.loading, self._load_over = tool, None
        still_loading = False
        try:
            try:
                await self._gcode(
                    f"AUTO_FEEDING EXTRUDER={tool} LOAD=1", timeout=LOAD_TIMEOUT_S, timeout_code="load_timeout"
                )
            except PrinterError as e:
                if e.code == "printer_refused":
                    raise PrinterError("load_failed", e.detail, tool=label) from None
                # no answer: Klipper may still be loading, the printer stays busy until its feeder says it's over
                still_loading = True
                code = "load_timeout" if e.code == "load_timeout" else e.code
                raise PrinterError(code, e.detail, tool=label) from None
            fd = await self._feed_now(tool)
            if fd.get("channel_state") != "load_finish" or fd.get("channel_error") not in (None, "ok"):
                detail = f"{fd.get('channel_state')}/{fd.get('channel_error')}"
                raise PrinterError("load_failed", detail, tool=label)
        finally:
            if still_loading:
                self._load_over = lambda feed: (feed.get(tool) or {}).get("channel_state") not in LOADING_STATES
            else:
                self.loading = None
            self._wake.set()

    async def _feed_now(self, tool: int) -> JSON:
        """The feeder state of a tool as the printer reports it right now (not the cached state)."""
        try:
            r = await self._api().get(FEED_QUERY)
            r.raise_for_status()
            return _feed(r.json()["result"]["status"]).get(tool) or {}
        except _ANSWER_ERRORS as e:
            raise PrinterError("printer_unreachable", str(e)) from None

    # --- Timelapse: Moonraker root "timelapse" (MP4 and JPG with the same name) ---
    async def timelapses(self) -> list[JSON]:
        if not self.client:
            raise PrinterError("printer_offline")
        try:
            r = await self._api().get("/server/files/list", params={"root": "timelapse"})
        except httpx.HTTPError as e:
            raise PrinterError("printer_offline", str(e)) from None
        if r.status_code == 404:
            return []
        files = (r.json().get("result") or []) if r.status_code < 300 else []
        names = {f["path"] for f in files}
        out = []
        for f in files:
            n = f["path"]
            if not n.lower().endswith((".mp4", ".webm", ".mkv")) or "/" in n:
                continue
            jpg = n.rsplit(".", 1)[0] + ".jpg"
            out.append(
                {
                    "name": n,
                    "size": f.get("size"),
                    "modified": f.get("modified"),
                    "thumb": jpg if jpg in names else None,
                }
            )
        return out

    async def timelapse_fetch(self, name: str, dest: Path) -> None:
        if not self.client:
            raise PrinterError("printer_offline")
        try:
            async with self.client.stream(
                "GET", f"/server/files/timelapse/{quote(name)}", timeout=httpx.Timeout(600, connect=5)
            ) as r:
                if r.status_code >= 300:
                    raise PrinterError("timelapse_not_found")
                with open(dest, "wb") as fh:
                    async for chunk in r.aiter_bytes(1 << 16):
                        fh.write(chunk)
        except httpx.HTTPError as e:
            raise PrinterError("printer_offline", str(e)) from None

    async def timelapse_thumb(self, thumb: str) -> bytes | None:
        if not self.client:
            return None
        try:
            r = await self._api().get(f"/server/files/timelapse/{quote(thumb)}")
        except httpx.HTTPError:
            return None
        return r.content if r.status_code < 300 else None

    async def timelapse_delete(self, name: str, thumb: str | None) -> None:
        if not self.client:
            raise PrinterError("printer_offline")
        for n in [name] + ([thumb] if thumb else []):
            try:
                r = await self._api().delete(f"/server/files/timelapse/{quote(n)}")
            except httpx.HTTPError as e:
                raise PrinterError("printer_offline", str(e)) from None
            if r.status_code >= 300 and r.status_code != 404:
                raise PrinterError("timelapse_delete_failed", r.text[:200])

    async def send_job(self, path: Path, remote_name: str, mapping: list[int], start: bool, options: JobOptions) -> str:
        if not self.client:
            raise PrinterError("printer_offline")
        remote = f"{UPLOAD_DIR}/{remote_name}"
        if start:
            self.check_mapping(mapping)
        try:
            with open(path, "rb") as fh:
                r = await self._api().post(
                    "/server/files/upload",
                    data={"root": "gcodes", "path": UPLOAD_DIR},
                    files={"file": (remote_name, fh, "application/octet-stream")},
                    timeout=httpx.Timeout(600, connect=5),
                )
            if r.status_code >= 300:
                raise PrinterError("upload_failed", r.text[:200])
        except httpx.HTTPError as e:
            raise PrinterError("upload_failed", str(e)) from None
        if start and not self._u1:
            if self._box:
                # stored in the printer's variables file: stays set after this print
                for cmd in qidibox.map_commands(mapping):
                    await self._gcode(cmd)
            try:
                r = await self._api().post("/printer/print/start", params={"filename": remote}, timeout=120)
            except httpx.HTTPError as e:
                raise PrinterError("printer_offline", str(e)) from None
            if r.status_code >= 300:
                raise PrinterError("start_failed", r.text[:200])
        elif start:
            pairs = [f"[{i},{t}]" for i, t in enumerate(mapping) if t is not None and t >= 0]
            cmd = f"SDCARD_PRINT_FILE_WITH_PARAMETERS FILENAME={remote}"
            if pairs:
                cmd += f" MAP_TABLE=[{','.join(pairs)}]"
            if "bed_level" in options:
                cmd += f" BED_LEVEL={1 if options['bed_level'] else 0}"
            if "timelapse" in options:
                cmd += f" TIME_LAPSE_CAMERA={1 if options['timelapse'] else 0}"
            await self._gcode(cmd, timeout=120)
        self._meta.pop(remote, None)
        return remote

    async def _gcode(self, script: str, timeout: float = 30, timeout_code: str | None = None) -> None:
        """Run G-code and wait for Klipper's answer. timeout_code: error code when the answer doesn't come in time
        (the printer may still be working on it), instead of printer_unreachable."""
        try:
            r = await self._api().post(
                "/printer/gcode/script", params={"script": script}, timeout=httpx.Timeout(timeout, connect=5)
            )
        except httpx.ReadTimeout as e:
            raise PrinterError(timeout_code or "printer_unreachable", str(e)) from None
        except httpx.HTTPError as e:
            raise PrinterError("printer_unreachable", str(e)) from None
        if r.status_code >= 300:
            try:
                msg = r.json().get("error", {}).get("message", r.text)
            except ValueError:
                msg = r.text
            raise PrinterError("printer_refused", str(msg)[:300])
        self._wake.set()

    async def control(self, kind: str, args: JSON) -> None:
        if not self.client or self.state["status"] == "offline":
            raise PrinterError("printer_offline")
        if kind == "light":
            if not self._leds:
                raise PrinterError("not_supported")
            v = 1 if args.get("on") else 0
            led = self._leds[0].split(" ", 1)[1]
            # Klipper accepts all four channels, missing pins simply stay off
            await self._gcode(f"SET_LED LED={led} RED={v} GREEN={v} BLUE={v} WHITE={v}")
        elif kind == "temp":
            target = _num(args.get("target"), 0, 120 if args.get("heater") == "bed" else 320)
            if args.get("heater") == "bed":
                heater = "heater_bed"
            else:
                i = int(args.get("index") or 0)
                names = self._extruders or ["extruder"]
                if not 0 <= i < len(names):
                    raise PrinterError("invalid_action")
                heater = names[i]
            await self._gcode(f"SET_HEATER_TEMPERATURE HEATER={heater} TARGET={target:.0f}")
        elif kind == "speed":
            level = int(args.get("level") or 2)
            if level not in SPEED_LEVELS:
                raise PrinterError("invalid_action")
            await self._gcode(f"M220 S{SPEED_LEVELS[level]}")
        elif kind == "fan":
            name = args.get("name")
            speed = _num(args.get("speed"), 0, 1)
            if name not in self._fans:
                raise PrinterError("invalid_action")
            if self._fans[name] == "fan":
                await self._gcode(f"M106 S{round(speed * 255)}")
            else:
                await self._gcode(f"SET_FAN_SPEED FAN={self._fans[name].split(' ', 1)[1]} SPEED={speed:.2f}")
        elif kind == "home":
            self.ensure_idle()
            await self._gcode("G28", timeout=180)
        elif kind == "move":
            self.ensure_idle()
            axis = str(args.get("axis", "")).upper()
            dist = _num(args.get("dist"), -100, 100)
            if axis not in ("X", "Y", "Z"):
                raise PrinterError("invalid_action")
            if axis.lower() not in (self.state.get("homed") or ""):
                raise PrinterError("not_homed")
            feed = 600 if axis == "Z" else 6000
            await self._gcode(f"G91\nG1 {axis}{dist:.2f} F{feed}\nG90", timeout=60)
        elif kind == "filament":
            self.ensure_idle()
            if not self._objects or "gcode_macro AUTO_FEEDING" not in self._objects:
                raise PrinterError("not_supported")
            tool = int(args.get("tool") or 0)
            action = "LOAD=1" if args.get("action") == "load" else "UNLOAD=1"
            await self._gcode(f"AUTO_FEEDING EXTRUDER={tool} {action}", timeout=300)
        elif kind == "gcode":
            script = str(args.get("script") or "").strip()
            if not script or len(script) > 2000:
                raise PrinterError("invalid_action")
            await self._gcode(script, timeout=300)
        elif kind == "macro":
            name = str(args.get("name") or "")
            if f"gcode_macro {name}" not in (self._objects or []):
                raise PrinterError("invalid_action")
            await self._gcode(name, timeout=300)
        else:
            raise PrinterError("invalid_action")

    async def set_filament(self, index: int, entry: JSON, info: JSON) -> None:
        """U1 with the extended firmware: set the channel's filament like on the printer's screen."""
        if not self._u1:
            raise PrinterError("not_supported")
        if not self.client or self.state["status"] == "offline":
            raise PrinterError("printer_offline")
        try:
            r = await self._api().post("/printer/filament_detect/set", json=slots.u1_body(index, entry, info))
        except httpx.HTTPError as e:
            raise PrinterError("printer_unreachable", str(e)) from None
        if r.status_code == 404:
            raise PrinterError("not_supported")  # stock firmware: no endpoint for it
        try:
            res = r.json()
        except ValueError:
            res = {}
        res = res.get("result", res) if isinstance(res, dict) else {}
        if r.status_code >= 300 or (isinstance(res, dict) and res.get("state") == "error"):
            msg = (res.get("message") if isinstance(res, dict) else None) or r.text
            raise PrinterError("printer_refused", str(msg)[:300])
        self._wake.set()

    async def macros(self) -> list[JSON]:
        if not self.client:
            return []
        names = [o[12:] for o in (self._objects or []) if o.startswith("gcode_macro ")]
        names = [n for n in names if not HIDDEN_MACRO.match(n.upper())]
        desc: dict[str, str] = {}
        try:
            r = await self._api().get("/printer/objects/query?configfile=settings")
            settings = r.json()["result"]["status"]["configfile"]["settings"]
            for n in names:
                d = (settings.get(f"gcode_macro {n.lower()}") or {}).get("description") or ""
                if d and d != "G-Code macro":
                    desc[n] = d
        except _ANSWER_ERRORS:
            pass
        return [{"name": n, "description": desc.get(n, "")} for n in sorted(names)]

    async def console(self) -> list[JSON]:
        if not self.client:
            return []
        try:
            r = await self._api().get("/server/gcode_store", params={"count": 150})
            items = r.json().get("result", {}).get("gcode_store", [])
        except _ANSWER_ERRORS:
            return []
        return [
            {"time": i.get("time"), "type": i.get("type"), "text": i.get("message", "")}
            for i in items
            if not (i.get("type") == "response" and TEMP_REPORT.match(i.get("message", "")))
        ]

    def printer_objects(self) -> list[JSON]:
        return self._printer_objects

    async def skip_objects(self, ids: list[str]) -> None:
        # Klipper keeps the names in capitals, the G-code (and a choice made before the start) has them as written
        known = {o["id"].upper(): o["id"] for o in self._printer_objects}
        if not known:
            raise PrinterError("not_supported")
        names = []
        for i in ids:
            name = known.get(str(i).upper())
            if not name or not re.fullmatch(r"\S+", name):
                raise PrinterError("object_unknown", str(i))
            names.append(name)
        for name in names:
            await self._gcode(f"EXCLUDE_OBJECT NAME={name}")

    async def command(self, action: str) -> None:
        paths = {"pause": "/printer/print/pause", "resume": "/printer/print/resume", "cancel": "/printer/print/cancel"}
        if action not in paths:
            raise PrinterError("invalid_action")
        try:
            r = await self._api().post(paths[action])
        except httpx.HTTPError as e:
            raise PrinterError("printer_unreachable", str(e)) from None
        if r.status_code >= 300:
            raise PrinterError("printer_refused", r.text[:300])


def _feed(s: JSON) -> Feed:
    """filament_feed left|right of a status answer per extruder index."""
    feed: Feed = {}
    for side in ("left", "right"):
        for k, v in (s.get(f"filament_feed {side}") or {}).items():
            if k.startswith("extruder") and isinstance(v, dict):
                feed[int(k[8:] or 0)] = v
    return feed


def _can_feed(fd: JSON | None) -> bool:
    """A U1 feeder that loads by itself: module there, spool detected, auto feeding not switched off."""
    fd = fd or {}
    return bool(fd.get("module_exist") and fd.get("filament_detected") and not fd.get("disable_auto"))


def _label(i: object) -> str | None:
    return str(i + 1) if isinstance(i, int) and i >= 0 else None


def refills_done(ptc: JSON) -> list[Refill]:
    """Slots the printer has replaced in this print: extruders_replenished[old] = new."""
    rep = ptc.get("extruders_replenished") or []
    return [
        {"from": _label(i), "to": _label(r)}
        for i, r in enumerate(rep)
        if isinstance(r, int) and 0 <= r < len(rep) and r != i
    ]


def refill_info(ps: JSON, msm: JSON, ptc: JSON, feed: Feed, paused_for: float) -> Refill | None:
    """While print_stats is "paused": is the U1 refilling by itself? {"from": "4", "to": "3" | None} or None.

    Sure once the action code is PRINT_REPLENISHING. In the seconds before (runout reported, action still
    IDLE) the printer is still choosing: if refilling is on and a slot with the same filament is ready,
    expect it, for at most REFILL_DECIDE_S."""
    exc = ps.get("exception") or {}
    runout = exc.get("id") == RUNOUT_MODULE and exc.get("code") == RUNOUT_CODE
    action = msm.get("action_code")
    replenishing = action in (ACTION_REPLENISHING, "PRINT_REPLENISHING")
    if not (runout or replenishing):
        return None
    src = exc.get("index") if runout and isinstance(exc.get("index"), int) else None
    rep = ptc.get("extruders_replenished") or []
    if src is None:
        done = [i for i, r in enumerate(rep) if isinstance(r, int) and r != i]
        src = done[-1] if done else None
    to = rep[src] if src is not None and src < len(rep) and isinstance(rep[src], int) and rep[src] != src else None
    if replenishing:
        return {"from": _label(src), "to": _label(to)}
    if not ptc.get("auto_replenish_filament") or paused_for > REFILL_DECIDE_S or action not in (0, "IDLE", None):
        return None
    cand = refill_candidate(src, ptc, feed)
    return {"from": _label(src), "to": _label(cand)} if cand is not None else None


def refill_candidate(src: int | None, ptc: JSON, feed: Feed) -> int | None:
    """Which slot the U1 will take (like the firmware: the same slot if refilled, else the same vendor,
    type and sub-type and colour (any colour with replenish_ignore_color) in a slot that is loaded or ready)."""
    if src is None:
        return None
    f = feed.get(src) or {}
    if f.get("module_exist") and not f.get("disable_auto") and f.get("filament_detected"):
        return src
    keys = ("filament_vendor", "filament_type", "filament_sub_type")
    want = [_at(ptc.get(k), src) for k in keys]
    if not want[0] or want[0] == "NONE" or not want[1] or want[1] == "NONE":
        return None
    color = _at(ptc.get("filament_color_rgba"), src)
    near = None
    for i in range(len(ptc.get("filament_type") or [])):
        if i == src or [_at(ptc.get(k), i) for k in keys] != want:
            continue
        fd = feed.get(i) or {}
        if fd.get("channel_state") != "load_finish" and not (
            fd.get("module_exist") and not fd.get("disable_auto") and fd.get("filament_detected")
        ):
            continue
        if _at(ptc.get("filament_color_rgba"), i) == color:
            return i
        if ptc.get("replenish_ignore_color") and near is None:
            near = i
    return near


def _num(v: Any, lo: float, hi: float) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise PrinterError("invalid_action") from None
    if not lo <= x <= hi:
        raise PrinterError("invalid_action")
    return x


def _card_uid(card: Any) -> str | None:
    """Card UID of the RFID card (OpenRFID): hex in upper case."""
    raw = (card or {}).get("CARD_UID") if isinstance(card, dict) else None
    if isinstance(raw, list) and raw and any(raw):
        return "".join(f"{b & 0xFF:02X}" for b in raw)
    return None


def _at(lst: Any, i: int) -> Any:
    try:
        return lst[i]
    except (TypeError, IndexError):
        return None


async def probe(host: str, port: int = 7125, timeout: float = 3) -> JSON | None:
    """Is there a Moonraker at host:port? Returns a model suggestion and the name."""
    try:
        # own short-lived client: one host per call (network scan, adding a printer), nothing to reuse
        async with httpx.AsyncClient(base_url=f"http://{host}:{port}", timeout=timeout) as c:
            r = await c.get("/printer/info")
            if r.status_code != 200:
                return None
            info = r.json().get("result", {})
            q = await c.get("/printer/objects/query?print_task_config")
            is_u1 = q.status_code == 200 and "print_task_config" in q.json().get("result", {}).get("status", {})
            return {
                "protocol": "moonraker",
                "host": host,
                "port": port,
                "model": "snapmaker_u1" if is_u1 else None,
                "name": "Snapmaker U1" if is_u1 else (info.get("hostname") or "Klipper"),
                "serial": None,
            }
    except (httpx.HTTPError, ValueError):
        return None
