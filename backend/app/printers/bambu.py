"""Bambu Lab in LAN mode (Developer Mode): MQTT over TLS (8883) for state and commands,
FTPS (990, implicit TLS) for the upload to the microSD.

Findings from M0 (PLAN): the P1 only sends changes, so they are merged and `pushall` is requested
every 5 minutes. `mc_percent` includes the preparation; Plateful counts the
progress from the first layer. The FTPS data channel must reuse the TLS session. On
upload send close_notify (otherwise the X1 reports "426"), but wait only briefly for the answer (the P1 sends none).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import ftplib
import hashlib
import json
import logging
import re
import ssl
import threading
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any, TypedDict
from urllib.parse import quote

import paho.mqtt.client as mqtt

from ..engine import catalog
from . import slots
from .base import SPEED_LEVELS, Adapter, OnChange, PrinterError, empty_state
from .types import JSON, Camera, JobOptions, PrinterState, Refill, Status, Temp, Tool

log = logging.getLogger("plateful.bambu")

STATUS: dict[str, Status] = {
    "IDLE": "idle",
    "PREPARE": "preparing",
    "SLICING": "preparing",
    "RUNNING": "printing",
    "PAUSE": "paused",
    "FINISH": "finished",
    "FAILED": "error",
    "INIT": "idle",
    "OFFLINE": "offline",
}
NOZZLE_TYPES = ("brass", "stainless_steel", "hardened_steel")
PRINT_CANCELLED = 0x0300400C  # print_error after a cancelled print ("The task was canceled")
# Step before/between the print (stg_cur) → key for the web app
STAGES = {
    1: "leveling",
    2: "heating_bed",
    3: "vibration",
    4: "changing_filament",
    6: "runout",
    7: "heating_nozzle",
    8: "calibrating",
    9: "scanning",
    10: "inspecting",
    11: "identifying_plate",
    13: "homing",
    14: "cleaning",
    16: "paused_user",
    17: "paused_cover",
    19: "calibrating",
    20: "paused_nozzle_temp",
    21: "paused_bed_temp",
    22: "unloading",
    24: "loading",
    26: "paused_ams",
    29: "cooling_chamber",
    30: "paused_gcode",
    34: "paused_first_layer",
    35: "paused_clog",
}
PUSHALL_EVERY = 300
EXTERNAL_SPOOL = 254


def _tls() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # the printer's self-signed certificate
    return ctx


def _merge(dst: JSON, src: JSON) -> None:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge(dst[k], v)
        else:
            dst[k] = v


def _chamber(p: JSON) -> Temp | None:
    """Chamber temperature. Newer firmware only reports it under device.ctc.info.temp,
    packed there: low 16 bits current, high 16 bits target (0 = none). Older ones under chamber_temper."""
    ctc = ((p.get("device") or {}).get("ctc") or {}).get("info") or {}
    v = ctc.get("temp")
    if isinstance(v, (int, float)) and v > 0:
        v = int(v)
        cur, target = v & 0xFFFF, v >> 16
        return {"cur": cur, "target": target or None}
    if p.get("chamber_temper"):
        return {"cur": round(p["chamber_temper"]), "target": None}
    return None


class Humidity(TypedDict):
    humidity_level: int | None
    humidity: int | None


class BambuAdapter(Adapter):
    protocol = "bambu"
    CAPS = {
        "can_remap": True,  # ams_mapping of the start command
        "bed_level_option": True,
        "timelapse_option": True,
        "timelapse_default": False,
        "filament_system": "ams",
        "plateful_books_usage": True,  # the printer doesn't know Spoolman
        "rfid_vendor": "Bambu Lab",
        "skip_objects": "ids",
        "temp_control": True,
        "fan_control": "always",
        "speed_levels": 4,
        "jog": True,
        "gcode_console": "send",  # the printer doesn't answer G-code over MQTT
        "filament_load": True,  # switches to the slot
        "filament_unload": "current",
        "timelapses": True,
        "filament_swap": "live",  # ams_mapping takes several filaments per slot; a free AMS slot can be swapped
    }

    def check_ready(self, mapping: list[int]) -> None:
        """A Bambu takes a new print after a failed one (Bambu Studio allows it too); a fault that really
        blocks it is refused by the printer itself."""
        if self.state["status"] == "error":
            self.ensure_idle()
            return
        super().check_ready(mapping)

    def __init__(self, printer: JSON, on_change: OnChange) -> None:
        super().__init__(printer, on_change)
        self.raw: JSON = {}
        self.client: mqtt.Client | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.connected = False
        self._last_push = 0.0
        self._seq = 100
        self._lock = threading.Lock()
        self._task: asyncio.Task[None] | None = None
        self._dirty = asyncio.Event()
        self._runout_tray: int | None = None  # AMS slot that ran out while the print goes on (backup spool)
        self._refills: list[Refill] = []

    # --- Verbindung --------------------------------------------------------------
    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        if not self.printer.get("serial") or not self.printer.get("access_code"):
            await self._changed({**empty_state(), "error": "missing_access"})
            return
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"plateful-{self.id}-{int(time.time())}")
        c.username_pw_set("bblp", self.printer["access_code"])
        c.tls_set_context(_tls())
        c.reconnect_delay_set(2, 60)
        c.on_connect = self._on_connect
        c.on_disconnect = self._on_disconnect
        c.on_message = self._on_message
        self.client = c
        try:
            c.connect_async(self.printer["host"], 8883, keepalive=30)
            c.loop_start()
        except Exception as e:  # noqa: BLE001 – paho (socket, TLS, bad host): logged, paho keeps reconnecting
            log.warning("Bambu %s: %s", self.printer["host"], e)
        self._task = asyncio.create_task(self._pump(), name=f"bambu-{self.id}")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        if self.client:
            try:
                self.client.disconnect()
                self.client.loop_stop()
            except Exception:  # noqa: BLE001 – paho while shutting down (socket, thread state): nothing left to do
                pass

    def _topic(self, kind: str) -> str:
        return f"device/{self.printer['serial']}/{kind}"

    def _on_connect(self, c: mqtt.Client, userdata: object, flags: object, rc: object, props: object = None) -> None:
        if getattr(rc, "is_failure", False) or (isinstance(rc, int) and rc != 0):
            log.warning("Bambu %s: sign-in refused (%s)", self.printer["host"], rc)
            self.connected = False
            self._wake()
            return
        self.connected = True
        c.subscribe(self._topic("report"))
        self._publish({"pushing": {"sequence_id": "0", "command": "pushall"}})
        self._last_push = time.time()
        self._wake()

    def _on_disconnect(self, c: mqtt.Client, userdata: object, flags: object, rc: object, props: object = None) -> None:
        self.connected = False
        self._wake()

    def _on_message(self, c: mqtt.Client, userdata: object, msg: mqtt.MQTTMessage) -> None:
        try:
            data = json.loads(msg.payload)
        except ValueError:
            return
        with self._lock:
            _merge(self.raw, data)
        self._wake()

    def _wake(self) -> None:
        if self.loop:
            self.loop.call_soon_threadsafe(self._dirty.set)

    def _publish(self, payload: JSON) -> None:
        if self.client:
            self.client.publish(self._topic("request"), json.dumps(payload))

    async def _pump(self) -> None:
        """Pass on changes from the MQTT thread at most twice per second."""
        while True:
            try:
                await asyncio.wait_for(self._dirty.wait(), timeout=30)
            except TimeoutError:
                pass
            self._dirty.clear()
            if self.connected and time.time() - self._last_push > PUSHALL_EVERY:
                self._publish({"pushing": {"sequence_id": "0", "command": "pushall"}})
                self._last_push = time.time()
            with self._lock:
                raw = json.loads(json.dumps(self.raw.get("print", {})))
            await self._changed(self._normalize(raw) if self.connected else {**empty_state(), "error": None})
            await asyncio.sleep(0.5)

    # --- State -----------------------------------------------------------------
    def _normalize(self, p: JSON) -> PrinterState:
        st = empty_state()
        gs = p.get("gcode_state") or "IDLE"
        status = STATUS.get(gs, "idle")
        err = p.get("print_error") or 0
        if gs == "FAILED" and err in (0, PRINT_CANCELLED):
            # A cancelled print stays FAILED until the next start (the X1 also clears print_error);
            # like Klipper's "cancelled", that's idle
            status, err = "idle", 0
        layer, layers = p.get("layer_num"), p.get("total_layer_num")
        stg = p.get("stg_cur")
        if status == "printing" and (not layer) and stg not in (None, 0, 255, -1):
            status = "preparing"
        st["status"] = status
        if stg not in (None, 0, 255, -1):
            st["stage"] = STAGES.get(stg, "working")
        st["layer"], st["layers"] = layer, layers
        name = p.get("subtask_name") or None
        st["job_name"] = name
        st["job_file"] = p.get("gcode_file") or name
        if status in ("printing", "paused", "preparing", "finished"):
            if layers and layer:
                st["progress"] = round(min(1.0, layer / layers), 4)
            elif status == "finished":
                st["progress"] = 1.0
            else:
                st["progress"] = 0.0 if status == "preparing" else (p.get("mc_percent") or 0) / 100
            rem = p.get("mc_remaining_time")
            st["remaining"] = rem * 60 if isinstance(rem, (int, float)) and status != "finished" else None
        if status in ("printing", "paused", "preparing"):
            st["skipped_objects"] = [str(x) for x in p.get("s_obj") or []]
        if status == "error" or (err and status in ("paused", "error")):
            st["error"] = f"bambu_{err:08X}" if err else "print_failed"
        nd = p.get("nozzle_diameter")
        if nd not in (None, "", 0, "0"):
            nt = p.get("nozzle_type")
            st["nozzle"] = {"diameter": _nozzle_str(nd), "type": nt if nt in NOZZLE_TYPES else None}
        hms = p.get("hms") or []
        if hms:
            st["message"] = ";".join(f"{h.get('attr', 0):08X}_{h.get('code', 0):08X}" for h in hms[:3])

        st["temps"] = {
            "nozzle": [
                {"cur": round(p.get("nozzle_temper") or 0), "target": round(p.get("nozzle_target_temper") or 0)}
            ],
            "bed": {"cur": round(p.get("bed_temper") or 0), "target": round(p.get("bed_target_temper") or 0)},
            # P1 has no chamber sensor and still reports a fixed value
            "chamber": _chamber(p) if self._x1_like() else None,
        }
        tools: list[Tool] = []
        ams = (p.get("ams") or {}).get("ams") or []
        try:  # which slots hold a spool, also one without a chip that was never set
            exist = int(str((p.get("ams") or {}).get("tray_exist_bits")), 16)
        except (TypeError, ValueError):
            exist = None
        for unit in ams:
            uid = int(unit.get("id", 0))
            damp = _humidity(unit)
            for tray in unit.get("tray") or []:
                tid = int(tray.get("id", 0))
                index = uid * 4 + tid
                ttype = tray.get("tray_type") or None
                present = None if exist is None else bool(exist >> index & 1)
                tools.append(
                    {**self._tool(index, f"{'ABCD'[uid] if uid < 4 else uid}{tid + 1}", tray, ttype, present), **damp}
                )
        vt = p.get("vt_tray")
        if vt:
            tools.append(self._tool(EXTERNAL_SPOOL, "ext", vt, vt.get("tray_type") or None))
        st["tools"] = tools
        try:
            now = int((p.get("ams") or {}).get("tray_now", 255))
        except (TypeError, ValueError):
            now = 255
        if now != 255 and any(t["index"] == now for t in tools):
            st["active_tool"] = now
        self._refill(st, now, {t["index"]: t["label"] for t in tools})

        lights = {x.get("node"): x.get("mode") for x in p.get("lights_report") or []}
        if "chamber_light" in lights:
            st["light"] = lights["chamber_light"] == "on"
        if p.get("spd_lvl") in SPEED_LEVELS:
            st["speed"] = p["spd_lvl"]
            st["speed_percent"] = p.get("spd_mag")
        fans: dict[str, float] = {}
        for key, name in (("cooling_fan_speed", "part"), ("big_fan1_speed", "aux"), ("big_fan2_speed", "chamber")):
            v = p.get(key)
            if v is not None:
                try:
                    fans[name] = round(int(v) / 15, 2)
                except (TypeError, ValueError):
                    pass
        st["fans"] = fans
        st["homed"] = "xyz"  # Bambu handles this itself
        return st

    def _refill(self, st: PrinterState, tray: int, labels: dict[int, str]) -> None:
        """AMS backup ("filament auto refill"): the spool runs out, the print does not pause, the AMS feeds
        the same filament from another slot. Report that as an info (stage "refilling"), not as a problem.
        A runout that pauses (no backup spool) stays a pause."""
        if st["status"] not in ("printing", "preparing", "paused"):
            self._runout_tray, self._refills = None, []
            return
        cur = tray if tray in labels else None
        if st["status"] in ("printing", "preparing") and st.get("stage") == "runout":
            if self._runout_tray is None:
                self._runout_tray = cur if cur is not None else -1
            src = self._runout_tray if self._runout_tray >= 0 else None
            st["stage"] = "refilling"
            st["refill"] = {
                "from": labels.get(src) if src is not None else None,
                "to": labels.get(cur) if cur is not None and cur != src else None,
            }
        elif self._runout_tray is not None:
            if cur is not None and self._runout_tray >= 0 and cur != self._runout_tray:
                self._refills.append({"from": labels.get(self._runout_tray), "to": labels.get(cur)})
            self._runout_tray = None
        if self._refills:
            st["refills"] = list(self._refills)

    @staticmethod
    def _tool(index: int, label: str, tray: JSON, ttype: str | None, present: bool | None = None) -> Tool:
        color = tray.get("tray_color")
        uuid = tray.get("tray_uuid") or ""
        rfid = bool(uuid.strip("0"))  # Bambu spool with a chip
        remain = tray.get("remain") if rfid else None
        return {
            "index": index,
            "label": label,
            "type": ttype,
            "sub_type": tray.get("tray_sub_brands") or None,
            "vendor": "Bambu Lab" if rfid else None,
            "color": f"#{color[:6].upper()}" if ttype and color else None,
            "empty": not ttype and not present,
            "detected": bool(ttype) or bool(present),
            "loaded": None,
            "remain": remain if isinstance(remain, int) and remain >= 0 else None,
            "bambu_id": tray.get("tray_info_idx") or None,
            "uuid": uuid if rfid else None,
            "weight": _int(tray.get("tray_weight")) if rfid else None,
        }

    # --- Aktionen ----------------------------------------------------------------
    # --- Timelapse: /timelapse on the microSD (P1/A1: AVI, X1: MP4), images in /timelapse/thumbnail ---
    def _ftp_args(self) -> tuple[str, str]:
        if not self.printer.get("access_code"):
            raise PrinterError("printer_offline")
        return self.printer["host"], self.printer["access_code"]

    async def timelapses(self) -> list[JSON]:
        host, code = self._ftp_args()
        try:
            return await asyncio.to_thread(ftps_timelapses, host, code)
        except (OSError, ftplib.Error) as e:
            raise PrinterError("printer_offline", str(e)) from None

    async def timelapse_fetch(self, name: str, dest: Path) -> None:
        host, code = self._ftp_args()
        try:
            await asyncio.to_thread(ftps_download, host, code, f"/timelapse/{name}", dest)
        except ftplib.error_perm:
            raise PrinterError("timelapse_not_found") from None
        except (OSError, ftplib.Error) as e:
            raise PrinterError("printer_offline", str(e)) from None

    async def timelapse_thumb(self, thumb: str) -> bytes | None:
        host, code = self._ftp_args()
        try:
            return await asyncio.to_thread(ftps_read, host, code, f"/timelapse/thumbnail/{thumb}")
        except (OSError, ftplib.Error):
            return None

    async def timelapse_delete(self, name: str, thumb: str | None) -> None:
        host, code = self._ftp_args()
        paths = [f"/timelapse/{name}"] + ([f"/timelapse/thumbnail/{thumb}"] if thumb else [])
        try:
            await asyncio.to_thread(ftps_delete, host, code, paths)
        except (OSError, ftplib.Error) as e:
            raise PrinterError("timelapse_delete_failed", str(e)) from None

    async def send_job(self, path: Path, remote_name: str, mapping: list[int], start: bool, options: JobOptions) -> str:
        if not self.connected:
            raise PrinterError("printer_offline")
        path = Path(path)
        try:
            await asyncio.to_thread(ftps_upload, self.printer["host"], self.printer["access_code"], path, remote_name)
        except ftplib.all_errors as e:
            raise PrinterError("upload_failed", str(e)) from None
        if start:
            with zipfile.ZipFile(path) as z:
                gname = next(
                    (n for n in z.namelist() if n.startswith("Metadata/plate_") and n.endswith(".gcode")),
                    "Metadata/plate_1.gcode",
                )
                md5 = hashlib.md5(z.read(gname)).hexdigest().upper()
            use_ams = any(m is not None and 0 <= m < EXTERNAL_SPOOL for m in mapping)
            ams_mapping = [m if m is not None and m >= 0 else -1 for m in mapping] or [0]
            self._seq += 1
            cmd = {
                "print": {
                    "sequence_id": str(self._seq),
                    "command": "project_file",
                    "param": gname,
                    "project_id": "0",
                    "profile_id": "0",
                    "task_id": "0",
                    "subtask_id": "0",
                    "subtask_name": remote_name.removesuffix(".gcode.3mf"),
                    "url": f"file:///sdcard/{remote_name}",
                    "md5": md5,
                    "timelapse": bool(options.get("timelapse", False)),
                    "bed_type": "auto",
                    "bed_levelling": bool(options.get("bed_level", True)),
                    "flow_cali": bool(options.get("flow_cali", False)),
                    "vibration_cali": False,
                    "layer_inspect": False,
                    "use_ams": use_ams,
                    "ams_mapping": ams_mapping if use_ams else [],
                }
            }
            self._publish(cmd)
        return remote_name

    def _x1_like(self) -> bool:
        """X1 family (and newer models with a chamber sensor and an RTSPS camera) vs. P1/A1."""
        mid = self.printer.get("model") or ""
        if mid == "bambu_x1c":
            return True
        try:
            name = catalog.model(mid)["machine"]
        except KeyError:
            return False
        return any(k in name for k in ("X1", "H2", "P2S"))

    def camera(self) -> Camera | None:
        # P1/A1: JPEG stream on port 6000; X1: RTSPS video stream on 322 ("LAN Mode Liveview" on at the printer)
        code = self.printer.get("access_code") or ""
        if self._x1_like():
            return {
                "kind": "rtsps",
                "code": code,
                "url": f"rtsps://bblp:{quote(code, safe='')}@{self.printer['host']}:322/streaming/live/1",
            }
        return {"kind": "bambu", "host": self.printer["host"], "code": code}

    def _gcode_line(self, script: str) -> None:
        self._seq += 1
        self._publish(
            {"print": {"sequence_id": str(self._seq), "command": "gcode_line", "param": script.strip() + "\n"}}
        )

    async def control(self, kind: str, args: JSON) -> None:
        if not self.connected:
            raise PrinterError("printer_offline")
        self._seq += 1
        seq = str(self._seq)
        if kind == "light":
            self._publish(
                {
                    "system": {
                        "sequence_id": seq,
                        "command": "ledctrl",
                        "led_node": "chamber_light",
                        "led_mode": "on" if args.get("on") else "off",
                        "led_on_time": 500,
                        "led_off_time": 500,
                        "loop_times": 0,
                        "interval_time": 0,
                    }
                }
            )
        elif kind == "temp":
            bed = args.get("heater") == "bed"
            target = _num(args.get("target"), 0, 110 if bed else 300)
            self._gcode_line(f"M140 S{target:.0f}" if bed else f"M104 S{target:.0f}")
        elif kind == "speed":
            level = int(args.get("level") or 2)
            if level not in SPEED_LEVELS:
                raise PrinterError("invalid_action")
            self._publish({"print": {"sequence_id": seq, "command": "print_speed", "param": str(level)}})
        elif kind == "fan":
            ports = {"part": 1, "aux": 2, "chamber": 3}
            name = args.get("name")
            if name not in ports:
                raise PrinterError("invalid_action")
            speed = _num(args.get("speed"), 0, 1)
            self._gcode_line(f"M106 P{ports[name]} S{round(speed * 255)}")
        elif kind == "home":
            self.ensure_idle()
            self._gcode_line("G28")
        elif kind == "move":
            self.ensure_idle()
            axis = str(args.get("axis", "")).upper()
            if axis not in ("X", "Y", "Z"):
                raise PrinterError("invalid_action")
            dist = _num(args.get("dist"), -100, 100)
            feed = 600 if axis == "Z" else 3000
            self._gcode_line(f"G91\nG1 {axis}{dist:.2f} F{feed}\nG90")
        elif kind == "filament":
            self.ensure_idle()
            tool = int(args["tool"]) if args.get("tool") is not None else 0
            temp = int(_num(args.get("temp") or 220, 150, 300))
            target = 255 if args.get("action") == "unload" else tool
            self._publish(
                {
                    "print": {
                        "sequence_id": seq,
                        "command": "ams_change_filament",
                        "target": target,
                        "curr_temp": temp,
                        "tar_temp": temp,
                    }
                }
            )
        elif kind == "gcode":
            script = str(args.get("script") or "").strip()
            if not script or len(script) > 2000:
                raise PrinterError("invalid_action")
            self._gcode_line(script)
        else:
            raise PrinterError("not_supported")

    async def set_filament(self, index: int, entry: JSON, info: JSON) -> None:
        """Set the filament of an AMS slot or the external spool, as in Bambu Studio."""
        if not self.connected:
            raise PrinterError("printer_offline")
        self._seq += 1
        self._publish(slots.bambu_payload(index, entry, info, str(self._seq)))

    async def skip_objects(self, ids: list[str]) -> None:
        """As Bambu Studio's "skip parts": the label ids from the G-code."""
        if not self.connected:
            raise PrinterError("printer_offline")
        try:
            obj = [int(i) for i in ids]
        except ValueError:
            raise PrinterError("object_unknown") from None
        self._seq += 1
        self._publish({"print": {"sequence_id": str(self._seq), "command": "skip_objects", "obj_list": obj}})

    async def command(self, action: str) -> None:
        cmds = {"pause": "pause", "resume": "resume", "cancel": "stop"}
        if action not in cmds:
            raise PrinterError("invalid_action")
        if not self.connected:
            raise PrinterError("printer_offline")
        self._seq += 1
        self._publish({"print": {"sequence_id": str(self._seq), "command": cmds[action], "param": ""}})


def _num(v: Any, lo: float, hi: float) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise PrinterError("invalid_action") from None
    if not lo <= x <= hi:
        raise PrinterError("invalid_action")
    return x


def _nozzle_str(v: Any) -> str:
    """0.4 / "0.40" / "0.4" → "0.4" (as the profile names write it)."""
    try:
        return f"{float(v):g}"
    except (TypeError, ValueError):
        return str(v)


# --- FTPS ------------------------------------------------------------------------------


class _ImplicitFTPS(ftplib.FTP_TLS):
    """Bambu: implicit TLS on 990, data channel reuses the TLS session; close_notify is sent but its answer
    is only awaited briefly (see _send_close_notify)."""

    def __init__(self, *a: Any, **k: Any) -> None:
        super().__init__(*a, **k)
        self._sock: ssl.SSLSocket | None = None

    @property  # type: ignore[override]  # ftplib.FTP.sock is a plain attribute
    def sock(self) -> ssl.SSLSocket | None:
        return self._sock

    @sock.setter
    def sock(self, value: Any) -> None:
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value)
        self._sock = value

    def ntransfercmd(self, cmd: str, rest: int | str | None = None) -> tuple[Any, int | None]:
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:  # type: ignore[attr-defined]  # set by FTP_TLS.prot_p(), not in typeshed
            session = self.sock.session if self.sock else None
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=session)
        return conn, size

    def storbinary(
        self,
        cmd: str,
        fp: IO[bytes],  # type: ignore[override]  # typeshed: SupportsRead[bytes]
        blocksize: int = 65536,
        callback: Callable[[bytes], object] | None = None,
        rest: int | str | None = None,
    ) -> str:
        self.voidcmd("TYPE I")
        with self.transfercmd(cmd, rest) as conn:
            while buf := fp.read(blocksize):
                conn.sendall(buf)
            _send_close_notify(conn)  # type: ignore[arg-type]  # ntransfercmd wrapped it in TLS
        return self.voidresp()


def _send_close_notify(conn: ssl.SSLSocket) -> None:
    """End the TLS data channel properly. The X1 answers a channel closed without close_notify with
    "426 Failure reading network stream", the P1 never answers with its own close_notify. So send ours
    and wait only briefly for the reply."""
    conn.settimeout(3)
    try:
        conn.unwrap()
    except (OSError, ValueError):  # ssl.SSLError and timeouts are OSErrors
        pass


def ftps_upload(host: str, code: str, path: Path, remote_name: str) -> None:
    f = _ImplicitFTPS(context=_tls(), timeout=60)
    f.connect(host, 990)
    try:
        f.login("bblp", code)
        f.prot_p()
        with open(path, "rb") as fh:
            f.storbinary(f"STOR {remote_name}", fh)
    finally:
        try:
            f.quit()
        except ftplib.all_errors:
            f.close()


def _ftps(host: str, code: str) -> _ImplicitFTPS:
    f = _ImplicitFTPS(context=_tls(), timeout=60)
    f.connect(host, 990)
    f.login("bblp", code)
    f.prot_p()
    return f


def _quit(f: ftplib.FTP) -> None:
    try:
        f.quit()
    except ftplib.all_errors:
        f.close()


_MONTHS = {
    m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)
}


def parse_list(lines: list[str]) -> list[JSON]:
    """Unix LIST lines of the Bambu FTP: [{"name", "size", "dir", "modified"}]."""
    out: list[JSON] = []
    now = dt.datetime.now()
    for ln in lines:
        parts = ln.split(None, 8)
        if len(parts) < 9:
            continue
        mode, size, mon, day, tm, name = parts[0], parts[4], parts[5], parts[6], parts[7], parts[8]
        modified = None
        try:
            if ":" in tm:
                d = dt.datetime(now.year, _MONTHS[mon], int(day), *map(int, tm.split(":")))  # type: ignore[arg-type]  # mypy reads *args as tzinfo
                if d > now + dt.timedelta(days=1):
                    d = d.replace(year=now.year - 1)
            else:
                d = dt.datetime(int(tm), _MONTHS[mon], int(day))
            modified = d.timestamp()
        except (KeyError, ValueError):
            pass
        out.append(
            {
                "name": name,
                "size": int(size) if size.isdigit() else None,
                "dir": mode.startswith("d"),
                "modified": modified,
            }
        )
    return out


def _video_time(name: str) -> float | None:
    """video_2026-11-28_16-47-00.avi → Unix time."""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-(\d{2})", name)
    if not m:
        return None
    try:
        return dt.datetime(*map(int, m.groups())).timestamp()  # type: ignore[arg-type]  # mypy reads *args as tzinfo
    except ValueError:
        return None


def ftps_timelapses(host: str, code: str) -> list[JSON]:
    f = _ftps(host, code)
    try:
        lines: list[str] = []
        try:
            f.retrlines("LIST /timelapse", lines.append)
        except ftplib.error_perm:
            return []
        thumbs: list[str] = []
        try:
            f.retrlines("LIST /timelapse/thumbnail", thumbs.append)
        except ftplib.error_perm:
            pass
    finally:
        _quit(f)
    tnames = {x["name"] for x in parse_list(thumbs)}
    out: list[JSON] = []
    for x in parse_list(lines):
        if x["dir"] or not x["name"].lower().endswith((".avi", ".mp4")):
            continue
        jpg = x["name"].rsplit(".", 1)[0] + ".jpg"
        out.append(
            {
                "name": x["name"],
                "size": x["size"],
                "modified": _video_time(x["name"]) or x["modified"],
                "thumb": jpg if jpg in tnames else None,
            }
        )
    return out


def ftps_download(host: str, code: str, remote: str, dest: Path) -> None:
    f = _ftps(host, code)
    try:
        with open(dest, "wb") as fh:
            f.retrbinary(f"RETR {remote}", fh.write, blocksize=1 << 16)
    finally:
        _quit(f)


def ftps_read(host: str, code: str, remote: str) -> bytes:
    buf = bytearray()
    f = _ftps(host, code)
    try:
        f.retrbinary(f"RETR {remote}", buf.extend)
    finally:
        _quit(f)
    return bytes(buf)


def ftps_delete(host: str, code: str, paths: list[str]) -> None:
    f = _ftps(host, code)
    try:
        for i, p in enumerate(paths):
            try:
                f.delete(p)
            except ftplib.error_perm:
                if i == 0:
                    raise
    finally:
        _quit(f)


# MQTT reason codes for a wrong access code (MQTT 3.1.1: 4/5, MQTT 5: 134/135)
_AUTH_CODES = {4, 5, 134, 135}


def _probe_error(exc: BaseException) -> PrinterError:
    """Error of the connection attempt → clear code for the setup:
    bambu_refused: port closed, usually LAN mode or developer mode off;
    bambu_busy: the printer drops the connection, usually too many open connections (Bambu Studio, Handy app);
    printer_unreachable: no answer at all (wrong address, printer off)."""
    if isinstance(exc, ConnectionRefusedError):
        return PrinterError("bambu_refused", str(exc))
    if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, ssl.SSLEOFError)):
        return PrinterError("bambu_busy", str(exc))
    return PrinterError("printer_unreachable", str(exc))


async def probe(
    host: str, serial: str, code: str, timeout: float = 8, client_factory: Callable[[], Any] | None = None
) -> JSON:
    """Check access: MQTT sign-in and an answer to pushall. Raises PrinterError with
    bambu_auth (wrong access code), bambu_refused, bambu_busy, printer_unreachable or no_answer."""
    done = threading.Event()
    result: JSON = {}

    def on_connect(c: Any, u: object, f: object, rc: object, p: object = None) -> None:
        if getattr(rc, "is_failure", False) or (isinstance(rc, int) and rc != 0):
            value = getattr(rc, "value", rc)
            result["error"] = "bambu_auth" if value in _AUTH_CODES else "bambu_busy"
            done.set()
            return
        result["connected"] = True
        c.subscribe(f"device/{serial}/report")
        c.publish(f"device/{serial}/request", json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}}))

    def on_disconnect(c: Any, u: object, f: object = None, rc: object = None, p: object = None) -> None:
        # dropped before the sign-in was answered: the printer takes no further connections
        if not result.get("connected") and not result.get("error"):
            result["error"] = "bambu_busy"
            done.set()

    def on_message(c: Any, u: object, m: Any) -> None:
        try:
            result["print"] = json.loads(m.payload).get("print", {})
        except ValueError:
            pass
        done.set()

    if client_factory:
        c = client_factory()
    else:
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"plateful-probe-{int(time.time())}")
        c.tls_set_context(_tls())
    c.username_pw_set("bblp", code)
    c.on_connect, c.on_message, c.on_disconnect = on_connect, on_message, on_disconnect
    try:
        await asyncio.to_thread(c.connect, host, 8883, 20)
    except (OSError, ValueError) as e:  # socket/TLS errors; ValueError: paho rejects the host
        raise _probe_error(e) from None
    c.loop_start()
    try:
        ok = await asyncio.to_thread(done.wait, timeout)
    finally:
        c.disconnect()
        c.loop_stop()
    if result.get("error"):
        raise PrinterError(result["error"])
    if not ok:
        raise PrinterError("no_answer")
    answer: JSON = result.get("print", {})
    return answer


def _int(v: Any) -> int | None:
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _humidity(unit: JSON) -> Humidity:
    """Humidity of one AMS, only read (pre-print check). `humidity` is Bambu's level 1–5, where 1 is the
    dampest and 5 the driest (Bambu Studio draws level 1 as a full drop and its colour scale starts red);
    newer firmware also sends `humidity_raw` in percent."""
    level, raw = _int(unit.get("humidity")), _int(unit.get("humidity_raw"))
    return {
        "humidity_level": level if level and level <= 5 else None,
        "humidity": raw if raw is not None and raw <= 100 else None,
    }
