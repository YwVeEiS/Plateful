"""Anycubic printers in LAN Mode (Kobra S1 / S1 Max, Kobra 3, Kobra 4, Kobra X) with their original firmware.

EXPERIMENTAL: built from the protocol as documented by the community and tested against recorded and rebuilt
messages only (tests/test_anycubic.py), not on a printer of our own. tools/anycubic_probe.py records what a real
printer sends.

How it works (LAN Mode on at the printer: Settings → Network → LAN Mode; the printer then leaves Anycubic's cloud):
  1. GET http://<host>:18910/info: model id, a token, the control URL and the upload URL. ctrlType "cloud" = LAN Mode off.
  2. Signed POST to the control URL; the answer is the sign-in for the printer's own MQTT broker, AES-128-CBC
     encrypted with half of the token (aes.py). The sign-in changes, so it is fetched again for every connection.
  3. MQTT over TLS (port 9883, self-signed): reports on anycubic/anycubicCloud/v1/printer/public/<model>/<device>/…,
     queries and commands to …/web/printer/<model>/<device>/<type>. Plateful asks for the state every 15 s.
  4. Printing: the G-code goes to the printer's upload URL (multipart), then print/start with the ACE mapping.
  5. Camera: video/startCapture, then an HTTP-FLV stream (H.264) on port 18088, turned into JPEG frames by ffmpeg.

The handshake and the message formats follow the AGPL-3.0 project anycubic_ha_local
(github.com/chrisfore/anycubic_ha_local, research/PROTOCOL-VALIDATED.md) and the protocol notes of the MIT-licensed
anycubic-lan library (github.com/Nino6689/anycubic-lan, docs/PROTOCOL.md). See THIRD_PARTY.md.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import random
import re
import ssl
import string
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import paho.mqtt.client as mqtt

from ..background import LogThrottle, stop_task
from . import aes
from .base import BUSY, Adapter, OnChange, PrinterError, empty_state
from .types import JSON, Camera, JobOptions, PrinterState, Status, Tool

log = logging.getLogger("plateful.anycubic")
_errors = LogThrottle(log)
# printer off, network gone: expected, logged in one line
_UNREACHABLE = (httpx.HTTPError, OSError, TimeoutError, ValueError)

INFO_PORT = 18910
CAMERA_PORT = 18088
BROKER_PORT = 9883
PREFIX = "anycubic/anycubicCloud/v1"
POLL_EVERY = 15.0
STALE_AFTER = 90.0  # no message for this long: connect again (with a fresh sign-in)
START_TIMEOUT = 15.0
EXTERNAL_SPOOL = 254  # the spool holder on the printer, as on Bambu
QUERIES = (
    ("info", "query"),
    ("tempature", "query"),
    ("fan", "query"),
    ("light", "query"),
    ("multiColorBox", "getInfo"),
    ("peripherie", "query"),
    ("extfilbox", "query"),
)

MODELS = {
    "20021": "Anycubic Kobra 2 Pro",
    "20022": "Anycubic Kobra 2 Plus",
    "20023": "Anycubic Kobra 2 Max",
    "20024": "Anycubic Kobra 3",
    "20025": "Anycubic Kobra S1",
    "20026": "Anycubic Kobra 3 Max",
    "20027": "Anycubic Kobra 3 V2",
    "20028": "Anycubic Kobra 4",
    "20029": "Anycubic Kobra S1 Max",
    "20030": "Anycubic Kobra X",
}
ENCLOSED = ("20025", "20029")  # chamber temperature, chamber light
NO_CAMERA = ("20021", "20022", "20023")
ACE_MODELS: dict[int | None, str] = {40001: "ACE Pro", 40002: "ACE 2"}

# project.state → (status, stage)
JOB_STATES: dict[str, tuple[Status, str | None]] = {
    "init": ("preparing", "working"),
    "downloading": ("preparing", "working"),
    "checking": ("preparing", "working"),
    "slicing": ("preparing", "working"),
    "preheating": ("preparing", "heating"),
    "auto_leveling": ("preparing", "leveling"),
    "vibrating": ("preparing", "vibration"),
    "flow_calibrating": ("preparing", "calibrating"),
    "printing": ("printing", None),
    "updated": ("printing", None),
    "resuming": ("printing", None),
    "resumed": ("printing", None),
    "stopping": ("printing", None),
    "pausing": ("paused", None),
    "paused": ("paused", None),
    "finished": ("finished", None),
    "stoped": ("idle", None),
    "stopped": ("idle", None),
    "failed": ("error", None),
}
# The printer's own codes (print reports, start answers). 200 = all right.
REASONS = {
    10101: "The printer is busy with another job",
    10105: "File download failed",
    10106: "Not enough memory, the job was cancelled",
    10107: "Filament broken",
    10110: "Start message not accepted",
    10113: "The file failed its MD5 check",
    10115: "The printer cannot read the file",
    10116: "Faulty slice file",
    10118: "X axis homing failed",
    10119: "Y axis homing failed",
    10120: "Z axis homing failed",
    10121: "Bed heating fault",
    10122: "Nozzle heating fault",
    10123: "Bed temperature sensor fault",
    10124: "Nozzle temperature sensor fault",
    10131: "Print head board fault",
    10133: "The file lacks needed commands",
    10402: "Filament broken, load new filament",
    10408: "Print head or mainboard firmware too old",
    11503: "Problem with the ACE connection",
    11504: "Unknown feed slot",
    11509: "The ACE does not answer",
    11511: "Extrusion fault",
    11518: "Filament is stuck",
    11530: "ACE heater fault, drying stopped",
    11531: "The model has more than 8 colours",
    11801: "Spaghetti detected, print paused",
    11900: "Nozzle size does not match the file",
}
USER_REASONS = (10401, 10601)  # paused / stopped by the user: no error
UPLOAD_ERRORS = {
    19005: "not understood",
    19006: "not understood",
    19007: "file name or type refused",
    19008: "could not be saved",
    19009: "could not be saved",
    19010: "not enough free space",
    19011: "3MF refused",
}
SAFE_NAME = re.compile(r"[^A-Za-z0-9 ._()+\-]")


class LanModeOff(PrinterError):
    def __init__(self) -> None:
        super().__init__("lan_mode_off")


def _tls() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # the printer's self-signed certificate (link stays encrypted, on the LAN)
    return ctx


def _http(timeout: float = 8) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=4), follow_redirects=False)


@asynccontextmanager
async def _using(client: httpx.AsyncClient | None) -> AsyncIterator[httpx.AsyncClient]:
    """The adapter's client, or a short-lived one for a single call (discovery, adding a printer)."""
    if client is not None:
        yield client
        return
    async with _http() as c:
        yield c


def _int(v: Any) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str) and v.strip().lstrip("-").isdigit():
        return int(v)
    return None


def _hex(rgb: Any) -> str | None:
    if isinstance(rgb, list) and len(rgb) >= 3 and all(isinstance(x, int) for x in rgb[:3]):
        return "#" + "".join(f"{max(0, min(255, x)):02X}" for x in rgb[:3])
    return None


def _rgb(color: str | None) -> list[int]:
    h = str(color or "").lstrip("#")
    try:
        return [int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)]
    except (ValueError, IndexError):
        return [255, 255, 255]


def _on_host(host: str, supplied: Any, default_port: int) -> str | None:
    """A URL the printer gave, moved to the host we talk to: only port, path and query are taken from it
    (a device answering at the address must not send Plateful elsewhere)."""
    if not isinstance(supplied, str) or not supplied:
        return None
    try:
        parts = urlsplit(supplied)
        port = parts.port
    except ValueError:
        return None
    path = parts.path if parts.path.startswith("/") else "/" + parts.path
    return f"http://{host}:{port or default_port}{path}" + (f"?{parts.query}" if parts.query else "")


def sign(token: str, ts: int, nonce: str) -> str:
    first = hashlib.md5(token[:16].encode()).hexdigest()
    return hashlib.md5((first + str(ts) + nonce).encode()).hexdigest()


def decrypt_login(info_b64: str, token: str, iv_source: str) -> JSON:
    iv = iv_source.encode()[:16].ljust(16, b"\0")
    try:
        plain = aes.decrypt_cbc(base64.b64decode(info_b64), token[16:32].encode(), iv)
        data = json.loads(plain.decode())
    except (ValueError, UnicodeDecodeError):
        raise PrinterError("printer_refused", "sign-in could not be read") from None
    if not isinstance(data, dict):
        raise PrinterError("printer_refused", "sign-in could not be read")
    return data


async def fetch_info(host: str, timeout: float = 6, client: httpx.AsyncClient | None = None) -> JSON | None:
    """The printer's discovery document, or None if nothing Anycubic-like answers."""
    async with _using(client) as c:
        try:
            r = await c.get(f"http://{host}:{INFO_PORT}/info", timeout=httpx.Timeout(timeout, connect=4))
        except httpx.HTTPError:
            return None
    if r.status_code != 200:
        return None
    try:
        info = json.loads(r.text)  # served without a JSON content type
    except ValueError:
        return None
    if not isinstance(info, dict) or not ("modelId" in info or "ctrlType" in info):
        return None
    return info


async def handshake(host: str, client: httpx.AsyncClient | None = None) -> JSON:
    """Sign-in for the broker: {host, port, username, password, device_id, model_id, serial, name}."""
    info = await fetch_info(host, client=client)
    if info is None:
        raise PrinterError("printer_unreachable")
    if info.get("ctrlType") == "cloud":
        raise LanModeOff()
    token, ctrl, model = info.get("token"), info.get("ctrlInfoUrl"), info.get("modelId")
    if not isinstance(token, str) or len(token) < 32 or not ctrl or model in (None, ""):
        raise PrinterError("printer_not_supported", "no LAN Mode handshake (older firmware?)")
    ts = int(time.time() * 1000)
    nonce = "".join(random.choices(string.ascii_letters + string.digits, k=6))
    did = "".join(random.choices(string.ascii_uppercase + string.digits, k=32))
    url = _on_host(host, ctrl, INFO_PORT)
    if not url:
        raise PrinterError("printer_not_supported", "bad control URL")
    url += ("&" if "?" in url else "?") + f"ts={ts}&nonce={nonce}&sign={sign(token, ts, nonce)}&did={did}"
    async with _using(client) as c:
        try:
            r = await c.post(url, timeout=httpx.Timeout(8, connect=4))
        except httpx.HTTPError as e:
            raise PrinterError("printer_unreachable", type(e).__name__) from None
    try:
        answer = json.loads(r.text)
    except ValueError:
        raise PrinterError("printer_refused", "no JSON from the printer") from None
    sealed = answer.get("data") if isinstance(answer, dict) else None
    if not isinstance(answer, dict) or answer.get("code") != 200 or not isinstance(sealed, dict):
        raise PrinterError("printer_refused", f"code {answer.get('code') if isinstance(answer, dict) else '?'}")
    data = decrypt_login(str(sealed.get("info") or ""), token, str(sealed.get("token") or ""))
    m = re.match(r"mqtts?://([^:/]+)(?::(\d+))?", str(data.get("broker") or ""))
    if not m or not all(data.get(k) for k in ("username", "password", "deviceId")):
        raise PrinterError("printer_refused", "incomplete sign-in")
    return {
        "host": host,
        "port": int(m.group(2) or BROKER_PORT),
        "username": data["username"],
        "password": data["password"],
        "device_id": data["deviceId"],
        "model_id": str(model),
        "serial": info.get("cn") if isinstance(info.get("cn"), str) else None,
        "name": info.get("modelName") if isinstance(info.get("modelName"), str) else None,
    }


def model_for(model_id: Any) -> str | None:
    """Machine profile for a model id (the ones Orca has, the S1 Max from Plateful's extra profiles)."""
    name = {"20024": "Anycubic Kobra 3", "20025": "Anycubic Kobra S1", "20029": "Anycubic Kobra S1 Max"}.get(
        str(model_id)
    )
    return f"orca:{name} 0.4 nozzle" if name else None


async def probe(host: str, timeout: float = 4) -> JSON | None:
    """Is there an Anycubic printer at host? Raises LanModeOff when it is one with LAN Mode off."""
    info = await fetch_info(host, timeout)
    if info is None or "modelId" not in info:
        return None
    mid = str(info.get("modelId"))
    return {
        "protocol": "anycubic",
        "host": host,
        "port": None,
        "model": model_for(mid),
        "name": info.get("modelName") or MODELS.get(mid, "Anycubic"),
        "serial": info.get("cn"),
        "printer_type": MODELS.get(mid, mid),
        "lan_mode": info.get("ctrlType") != "cloud",
    }


def gcode_filaments(path: Path) -> tuple[list[str], list[str]]:
    """Filament colours and types the slicer wrote into the G-code (Orca: config block at the end)."""
    colors: list[str] = []
    types: list[str] = []
    try:
        size = path.stat().st_size
        with open(path, "rb") as fh:
            head = fh.read(256 * 1024)
            fh.seek(max(0, size - 512 * 1024))
            tail = fh.read()
    except OSError:
        return colors, types
    text = (head + b"\n" + tail).decode("utf-8", "ignore")
    m = re.search(r"^; filament_colour = (.*)$", text, re.M)
    if m:
        colors = [c.strip() for c in m.group(1).split(";")]
    m = re.search(r"^; filament_type = (.*)$", text, re.M)
    if m:
        types = [t.strip() for t in m.group(1).split(";")]
    return colors, types


def ams_settings(mapping: list[int], tools: list[Tool], colors: list[str], types: list[str]) -> JSON:
    """print/start's filament mapping: one entry per used filament, ams_index = ACE slot (box*4 + slot)."""
    used = [(i, m) for i, m in enumerate(mapping) if m is not None and m >= 0]
    if not used or all(m == EXTERNAL_SPOOL for _, m in used):
        return {"use_ams": False, "ams_box_mapping": []}
    by_index = {t["index"]: t for t in tools}
    out: list[JSON] = []
    for i, m in used:
        t: Tool | JSON = by_index.get(m) or {}
        paint = colors[i] if i < len(colors) and colors[i] else t.get("color")
        out.append(
            {
                "paint_index": i,
                "ams_index": m,
                "paint_color": _rgb(paint),
                "ams_color": _rgb(t.get("color")),
                "material_type": (types[i] if i < len(types) and types[i] else None) or t.get("type") or "PLA",
            }
        )
    return {"use_ams": True, "ams_box_mapping": out}


class AnycubicAdapter(Adapter):
    protocol = "anycubic"
    # LAN Mode: temperatures, light, speed and fans (fans and speed only during a print, see control())
    CAPS = {"temp_control": True, "fan_control": "printing", "speed_levels": 3, "experimental": "anycubic"}

    def __init__(self, printer: JSON, on_change: OnChange) -> None:
        super().__init__(printer, on_change)
        self.loop: asyncio.AbstractEventLoop | None = None
        self.client: mqtt.Client | None = None
        self.login: JSON | None = None
        self.connected = False
        self.raw: JSON = {}  # last data per report type
        self.boxes: dict[int, JSON] = {}  # ACE units by id, slots merged by index
        self.reason: int | None = None  # last code the printer gave with a print report
        self._inbox: asyncio.Queue[tuple[str | None, bytes]] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None
        self._last_msg = 0.0
        self._start_wait: asyncio.Future[Any] | None = None
        self._video_wait: asyncio.Future[Any] | None = None
        self.http: httpx.AsyncClient | None = None  # handshake and upload over HTTP; MQTT has its own client

    # --- connection --------------------------------------------------------------------
    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.http = _http()
        self._task = asyncio.create_task(self._run(), name=f"anycubic-{self.id}")

    async def stop(self) -> None:
        await stop_task(self._task)
        self._disconnect()
        c, self.http = self.http, None
        if c is not None:
            await c.aclose()

    def _disconnect(self) -> None:
        c, self.client = self.client, None
        self.connected = False
        if c:
            try:
                c.disconnect()
                c.loop_stop()
            except Exception:  # noqa: BLE001 – paho while shutting down (socket, thread state): nothing left to do
                pass

    async def _run(self) -> None:
        delay = 5.0
        while True:
            try:
                await self._session()
                delay = 5.0
            except asyncio.CancelledError:
                raise
            except PrinterError as e:
                if self.state["status"] != "offline" or self.state.get("error") != e.code:
                    log.info("Anycubic %s: %s %s", self.printer.get("host"), e.code, e.detail)
                    await self._changed({**empty_state(), "error": e.code if e.code == "lan_mode_off" else None})
            except Exception as e:  # noqa: BLE001 – printer off, network gone; the loop must keep reconnecting
                if not isinstance(e, _UNREACHABLE):
                    _errors.exception(f"{self.id}:session", "Anycubic %s: session", self.printer.get("host"))
                if self.state["status"] != "offline":
                    log.info("Anycubic %s not reachable: %s", self.printer.get("host"), type(e).__name__)
                    await self._changed(empty_state())
            self._disconnect()
            await asyncio.sleep(delay)
            delay = min(60.0, delay * 2)

    async def _session(self) -> None:
        self.login = await handshake(self.printer["host"], self.http)
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"plateful-{uuid.uuid4().hex[:12]}")
        c.username_pw_set(self.login["username"], self.login["password"])
        c.tls_set_context(_tls())
        c.on_connect = self._on_connect
        c.on_disconnect = self._on_disconnect
        c.on_message = self._on_message
        self.client = c
        c.connect_async(self.login["host"], self.login["port"], keepalive=60)
        c.loop_start()
        await self._serve()

    async def _serve(self) -> None:
        """Handle reports and ask for the state until the connection goes quiet or drops."""
        self._last_msg = time.monotonic()
        next_poll = 0.0
        while True:
            now = time.monotonic()
            if self.connected and now >= next_poll:
                self.poll()
                next_poll = now + POLL_EVERY
            try:
                topic, payload = await asyncio.wait_for(self._inbox.get(), 1.0)
            except TimeoutError:
                topic = None
            if topic == "__disconnect__":
                raise ConnectionError("broker connection lost")
            if topic is not None:
                self._last_msg = time.monotonic()
                if self.apply(topic, payload):
                    await self._changed(self.normalize())
            if time.monotonic() - self._last_msg > STALE_AFTER:
                raise ConnectionError("no reports")

    def _on_connect(self, c: mqtt.Client, userdata: object, flags: object, rc: object, props: object = None) -> None:
        if getattr(rc, "is_failure", False) or (isinstance(rc, int) and rc != 0):
            self._post("__disconnect__", b"")
            return
        self.connected = True
        login = self.login or {}
        c.subscribe(f"{PREFIX}/printer/public/{login['model_id']}/{login['device_id']}/#")
        self._post("__connected__", b"")

    def _on_disconnect(self, *args: object) -> None:
        if self.connected:
            self.connected = False
            self._post("__disconnect__", b"")

    def _on_message(self, c: mqtt.Client, userdata: object, msg: mqtt.MQTTMessage) -> None:
        self._post(msg.topic, msg.payload)

    def _post(self, topic: str, payload: bytes) -> None:
        if self.loop:
            self.loop.call_soon_threadsafe(self._inbox.put_nowait, (topic, payload))

    # --- messages ------------------------------------------------------------------------
    def publish(self, mtype: str, action: str, data: Any) -> None:
        if not self.client or not self.connected or not self.login:
            raise PrinterError("printer_offline")
        body = {
            "type": mtype,
            "action": action,
            "timestamp": int(time.time() * 1000),
            "msgid": str(uuid.uuid4()),
            "data": data,
        }
        topic = f"{PREFIX}/web/printer/{self.login['model_id']}/{self.login['device_id']}/{mtype}"
        info = self.client.publish(topic, json.dumps(body))
        if getattr(info, "rc", 0) not in (0, None):
            raise PrinterError("printer_offline")

    def poll(self) -> None:
        for mtype, action in QUERIES:
            try:
                self.publish(mtype, action, {} if mtype != "multiColorBox" else None)
            except PrinterError:
                return

    def apply(self, topic: str, payload: bytes) -> bool:
        """Fold one report into the raw state. True if the state may have changed."""
        if topic == "__connected__":
            return True
        try:
            obj: Any = json.loads(payload)
        except (ValueError, TypeError):
            return False
        if not isinstance(obj, dict) or topic.endswith("/response"):
            return False
        mtype = obj.get("type")
        if mtype == "":
            return False  # the Kobra X sends many of these, they carry nothing
        mtype = mtype or (topic.split("/")[-2] if topic.endswith("/report") else topic.split("/")[-1])
        action, data, code = obj.get("action"), obj.get("data"), _int(obj.get("code"))
        if mtype == "print":
            if action == "start" and self._start_wait and not self._start_wait.done():
                st = str(obj.get("state") or "")
                if code not in (None, 200) or st in (
                    "failed",
                    "done",
                    "preheating",
                    "printing",
                    "downloading",
                    "checking",
                    "init",
                ):
                    self._start_wait.set_result({"code": code, "state": st, "msg": obj.get("msg")})
            if code is not None and code != 200:
                self.reason = code
            elif action == "start" and code == 200:
                self.reason = None
            if isinstance(data, dict) and "progress" in data:
                self.raw["print"] = data
            return True
        if mtype == "video":
            if self._video_wait and not self._video_wait.done() and action == "startCapture":
                self._video_wait.set_result(code in (None, 200))
            return False
        if mtype == "multiColorBox":
            boxes = (data or {}).get("multi_color_box") if isinstance(data, dict) else None
            for b in boxes or []:
                if isinstance(b, dict) and _int(b.get("id")) is not None:
                    self._merge_box(b)
            return bool(boxes)
        if mtype == "light":
            if isinstance(data, dict):
                lights: Any = data.get("lights") if isinstance(data.get("lights"), list) else [data]
                if action == "control" and code not in (None, 200):
                    return False  # a refused command: keep the last real reading
                for li in lights:
                    if isinstance(li, dict) and _int(li.get("type")) == 2:
                        self.raw["light"] = li
                return True
            return False
        if mtype == "info" and isinstance(data, dict):
            if data.get("project") is None and self.raw.get("print"):
                self.raw.pop("print", None)  # job over: a finished print must not look live
            self.raw["info"] = data
            return True
        if mtype in ("tempature", "fan", "peripherie", "extfilbox") and isinstance(data, dict):
            self.raw[mtype] = {**(self.raw.get(mtype) or {}), **data}
            return True
        return False

    def _merge_box(self, b: JSON) -> None:
        bid = _int(b["id"])
        if bid is None:  # the caller only passes boxes with an id
            return
        box = self.boxes.setdefault(bid, {"id": bid, "slots": {}})
        for k, v in b.items():
            if k == "slots" and isinstance(v, list):
                for s in v:
                    idx = _int(s.get("index")) if isinstance(s, dict) else None
                    if idx is not None:
                        box["slots"][idx] = {**box["slots"].get(idx, {}), **s}
            elif k != "id" and v is not None:
                box[k] = v

    # --- state -----------------------------------------------------------------------------
    def model_id(self) -> str:
        return (self.login or {}).get("model_id") or ""

    def normalize(self) -> PrinterState:
        st = empty_state()
        if not self.connected:
            return st
        info = self.raw.get("info") or {}
        proj = info.get("project") if isinstance(info.get("project"), dict) else None
        last = info.get("last_project") if isinstance(info.get("last_project"), dict) else None
        job = {**(proj or {}), **(self.raw.get("print") or {})} if proj else None
        if job:
            raw = str(job.get("state") or "").lower()
            status, stage = JOB_STATES.get(raw, ("printing" if info.get("state") == "busy" else "idle", None))
            if _int(job.get("pause")) == 1:
                status = "paused"
        elif last and str(last.get("state") or "").lower() == "finished":
            status, stage, job = "finished", None, last
        else:
            status, stage = "idle", None
        st["status"], st["stage"] = status, stage
        if job:
            name = str(job.get("filename") or "").replace("\\", "/").rsplit("/", 1)[-1] or None
            st["job_file"] = name
            st["job_name"] = re.sub(r"(\.gcode)?(\.3mf)?$", "", name or "") or None
            st["layer"], st["layers"] = _int(job.get("curr_layer")), _int(job.get("total_layers"))
            prog = _int(job.get("progress"))
            if status == "finished":
                st["progress"] = 1.0
            elif prog is not None:
                st["progress"] = round(max(0, min(100, prog)) / 100, 4)
            rem = _int(job.get("remain_time"))
            st["remaining"] = rem * 60 if rem is not None and rem >= 0 and status != "finished" else None
        if self.reason and self.reason not in USER_REASONS:
            text = REASONS.get(self.reason, f"Anycubic error {self.reason}")
            if status in ("paused", "error"):
                st["error"] = text
            st["message"] = text if status in BUSY or status == "error" else None
        elif status == "error":
            st["error"] = "print_failed"

        temp = {**(info.get("temp") or {}), **(self.raw.get("tempature") or {})}

        def cur(k: str) -> int:
            try:
                return round(float(temp.get(k) or 0))
            except (TypeError, ValueError):
                return 0

        st["temps"] = {
            "nozzle": [{"cur": cur("curr_nozzle_temp"), "target": cur("target_nozzle_temp")}],
            "bed": {"cur": cur("curr_hotbed_temp"), "target": cur("target_hotbed_temp")},
        }
        if self.model_id() in ENCLOSED and temp.get("curr_chamber_temp"):
            st["temps"]["chamber"] = {"cur": cur("curr_chamber_temp"), "target": cur("target_chamber_temp") or None}
        fan = {
            **{k: info.get(k) for k in ("fan_speed_pct", "aux_fan_speed_pct") if k in info},
            **(self.raw.get("fan") or {}),
        }
        for key, name in (("fan_speed_pct", "part"), ("aux_fan_speed_pct", "aux")):
            v = _int(fan.get(key))
            if v is not None:
                st["fans"][name] = round(max(0, min(100, v)) / 100, 2)
        light = self.raw.get("light")
        if light and self.model_id() in ENCLOSED:
            st["light"] = _int(light.get("status")) == 1
        speed = _int(info.get("print_speed_mode"))
        st["speed"] = speed if speed in (1, 2, 3) else None
        st["tools"], st["active_tool"] = self._tools()
        return st

    def _tools(self) -> tuple[list[Tool], int | None]:
        tools: list[Tool] = []
        active: int | None = None
        for pos, bid in enumerate(sorted(self.boxes)):
            box = self.boxes[bid]
            unit = ACE_MODELS.get(_int(box.get("model_id")), "ACE")
            hum = _int(box.get("humidity")) or _int((box.get("drying_status") or {}).get("humidity"))
            loaded = _int(box.get("loaded_slot"))
            for idx in sorted(box["slots"]):
                s = box["slots"][idx]
                index = pos * 4 + idx
                ttype = str(s.get("type") or "").strip() or None
                remain = _int(s.get("consumables_percent"))
                tools.append(
                    {
                        "index": index,
                        "label": f"{'ABCD'[pos] if pos < 4 else pos + 1}{idx + 1}",
                        "type": ttype,
                        "sub_type": None,
                        "vendor": "Anycubic" if ttype and s.get("sku") else None,
                        "color": _hex(s.get("color")) if ttype else None,
                        "empty": not ttype,
                        "detected": bool(ttype),
                        "loaded": _int(s.get("status")) == 5,
                        "remain": remain if ttype and remain is not None and 0 <= remain <= 100 else None,
                        "bambu_id": None,
                        "uuid": None,
                        "weight": None,
                        "unit": unit,
                        "humidity": hum if hum and hum <= 100 else None,
                        "humidity_level": None,
                    }
                )
                if loaded is not None and loaded >= 0 and loaded == idx:
                    active = index
        ext = self.raw.get("extfilbox") or {}
        if ext or not tools:
            ttype = str(ext.get("type") or "").strip() or None
            tools.append(
                {
                    "index": EXTERNAL_SPOOL,
                    "label": "ext",
                    "type": ttype,
                    "sub_type": None,
                    "vendor": None,
                    "color": _hex(ext.get("color")) if ttype else None,
                    "empty": bool(ext) and not ttype and _int(ext.get("loaded")) != 1,
                    "detected": bool(ttype),
                    "loaded": _int(ext.get("loaded")) == 1 if ext else None,
                    "remain": None,
                    "bambu_id": None,
                    "uuid": None,
                    "weight": None,
                }
            )
        return tools, active

    # --- camera ------------------------------------------------------------------------------
    def camera(self) -> Camera | None:
        if self.model_id() in NO_CAMERA or (self.raw.get("peripherie") or {}).get("camera") == 0:
            return None
        url = (
            _on_host(self.printer["host"], ((self.raw.get("info") or {}).get("urls") or {}).get("rtspUrl"), CAMERA_PORT)
            or f"http://{self.printer['host']}:{CAMERA_PORT}/flv"
        )
        return {"kind": "flv", "url": url, "wake": self.camera_wake, "sleep": self.camera_sleep}

    async def camera_wake(self) -> None:
        """The stream only runs after startCapture; wait briefly for the printer's answer."""
        self._video_wait = asyncio.get_running_loop().create_future()
        try:
            self.publish("video", "startCapture", None)
            await asyncio.wait_for(self._video_wait, 5)
        except (TimeoutError, PrinterError):
            pass
        finally:
            self._video_wait = None
        await asyncio.sleep(0.5)

    async def camera_sleep(self) -> None:
        try:
            self.publish("video", "stopCapture", None)
        except PrinterError:
            pass

    # --- actions -------------------------------------------------------------------------------
    def check_mapping(self, mapping: list[int]) -> None:
        used = [m for m in mapping if m is not None and m >= 0]
        if EXTERNAL_SPOOL in used and len(set(used)) > 1:
            raise PrinterError("mapping_external_mixed")

    async def command(self, action: str) -> None:
        if action not in ("pause", "resume", "cancel"):
            raise PrinterError("invalid_action")
        self.publish("print", "stop" if action == "cancel" else action, {"taskid": "-1"})
        self.poll()

    async def control(self, kind: str, args: JSON) -> None:
        if kind == "light":
            on = bool(args.get("on"))
            self.publish("light", "control", {"type": 2, "status": 1 if on else 0, "brightness": 100 if on else 0})
        elif kind == "temp":
            bed = args.get("heater") == "bed"
            target = int(max(0, min(110 if bed else 320, float(args.get("target") or 0))))
            if self.state["status"] in BUSY:
                key = "target_hotbed_temp" if bed else "target_nozzle_temp"
                self.publish("print", "update", {"taskid": "-1", "settings": {key: target}})
            else:
                self.publish(
                    "tempature",
                    "set",
                    {
                        "type": 1 if bed else 0,
                        "target_hotbed_temp": target if bed else 0,
                        "target_nozzle_temp": 0 if bed else target,
                    },
                )
        elif kind in ("speed", "fan"):
            if self.state["status"] not in BUSY:
                raise PrinterError("not_while_idle")  # the printer ignores these without a job
            if kind == "speed":
                level = int(args.get("level") or 2)
                settings = {"print_speed_mode": max(1, min(3, level))}
            else:
                fan_key = {"part": "fan_speed_pct", "aux": "aux_fan_speed_pct"}.get(args.get("name") or "")
                if not fan_key:
                    raise PrinterError("invalid_action")
                settings = {fan_key: int(round(max(0.0, min(1.0, float(args.get("speed") or 0))) * 100))}
            self.publish("print", "update", {"taskid": "-1", "settings": settings})
        else:
            raise PrinterError("not_supported")
        self.poll()

    async def send_job(self, path: Path, remote_name: str, mapping: list[int], start: bool, options: JobOptions) -> str:
        if not self.connected:
            raise PrinterError("printer_offline")
        path = Path(path)
        name = SAFE_NAME.sub("_", remote_name)[:100]
        if not name.lower().endswith(".gcode"):
            name += ".gcode"
        stored = await self.upload(path, name)
        if start:
            colors, types = await asyncio.to_thread(gcode_filaments, path)
            settings = ams_settings(mapping, self.state.get("tools") or [], colors, types)
            await self.start_print(stored, path, settings, options)
        return stored

    async def upload(self, path: Path, name: str) -> str:
        info = await fetch_info(self.printer["host"], client=self.http)  # the upload URL carries a fresh token
        url = _on_host(self.printer["host"], (info or {}).get("fileUploadurl"), INFO_PORT)
        if not url:
            raise PrinterError("upload_failed", "the printer gave no upload address")
        size = path.stat().st_size
        try:
            async with _using(self.http) as c:
                with open(path, "rb") as fh:
                    r = await c.post(
                        url,
                        data={"filename": name},
                        files={"gcode": (name, fh, "application/octet-stream")},
                        headers={"X-File-Length": str(size)},
                        timeout=httpx.Timeout(900, connect=4),
                    )
        except httpx.HTTPError as e:
            raise PrinterError("upload_failed", type(e).__name__) from None  # the URL holds the token: not logged
        try:
            answer = r.json()
        except ValueError:
            answer = {}
        code = _int(answer.get("code")) if isinstance(answer, dict) else None
        if code in UPLOAD_ERRORS:
            raise PrinterError("upload_failed", UPLOAD_ERRORS[code])
        if r.status_code != 200 or code not in (None, 0, 200):
            raise PrinterError("upload_failed", f"{r.status_code} code {code}")
        kept = (answer.get("data") or {}).get("gcode") if isinstance(answer.get("data"), dict) else None
        return kept if isinstance(kept, str) and not SAFE_NAME.search(kept) and kept.endswith(".gcode") else name

    def start_messages(self, name: str, path: Path, settings: JSON, options: JobOptions) -> list[JSON]:
        """The start in two shapes: the short one confirmed on a Kobra S1 (firmware 2.7.2.7) first; the longer one
        anycubic_ha_local sends on an S1 Max only if the printer turns the first down as invalid (10110)."""
        short = {
            "taskid": "-1",
            "filename": name,
            "filepath": "/",
            "filetype": 1,
            "file_key": "",
            "file_name": "",
            "project_type": 1,
            "task_settings": {"ai_detect": 0, "camera_timelapse": 1 if options.get("timelapse") else 0},
            "ams_settings": settings,
        }
        md5 = hashlib.md5(path.read_bytes()).hexdigest()
        long = {
            "taskid": str(100_000_000 + random.randrange(900_000_000)),
            "filename": name,
            "filepath": "/",
            "filetype": 1,
            "filesize": path.stat().st_size,
            "md5": md5,
            "ams_settings": settings,
            "task_settings": {
                "auto_leveling": 1 if options.get("bed_level") else 0,
                "vibration_compensation": 0,
                "flow_calibration": 0,
                "timelapse": {"status": 1 if options.get("timelapse") else 0},
                "ai_settings": {"status": 0},
            },
        }
        return [short, long]

    async def start_print(self, name: str, path: Path, settings: JSON, options: JobOptions) -> None:
        shapes = await asyncio.to_thread(self.start_messages, name, path, settings, options)
        for n, data in enumerate(shapes):
            self._start_wait = asyncio.get_running_loop().create_future()
            try:
                self.publish("print", "start", data)
                answer = await asyncio.wait_for(self._start_wait, START_TIMEOUT)
            except TimeoutError:
                answer = None
            finally:
                self._start_wait = None
            if answer is None:
                self.poll()
                await asyncio.sleep(3)
                if self.state["status"] in BUSY:
                    return
                raise PrinterError("no_answer", "no answer to the start")
            code = answer["code"]
            if code in (None, 200) and answer["state"] != "failed":
                return
            if code == 10110 and n == 0:
                log.info("Anycubic %s: short start refused as invalid, sending the long form", self.printer["host"])
                continue
            if code == 10101:
                raise PrinterError("printer_busy")  # never sent again: a second start can spoil the running job
            raise PrinterError("printer_refused", REASONS.get(code, f"code {code}"))
