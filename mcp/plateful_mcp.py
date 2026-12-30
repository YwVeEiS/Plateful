#!/usr/bin/env python3
"""Plateful as an MCP server (stdio, Python standard library only).

With it an AI assistant can view printers, upload models, slice and – after asking –
print. It talks to the server through the normal Plateful API, with an account of its own.

Environment:
    PLATEFUL_URL       e.g. https://plateful.example.com
    PLATEFUL_TOKEN     access token (in Plateful under More → Access tokens, starts with plf_)
    or instead of the token:
    PLATEFUL_USER      user name (best an account of its own with the role "user")
    PLATEFUL_PASSWORD  password

Add it (Claude Code):
    claude mcp add plateful -e PLATEFUL_URL=… -e PLATEFUL_TOKEN=… -- python3 /path/to/plateful_mcp.py
"""
from __future__ import annotations

import http.cookiejar
import json
import mimetypes
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

VERSION = "0.1.8"
PROTOCOL = "2025-06-18"


# --- HTTP ------------------------------------------------------------------------------

class Api:
    def __init__(self) -> None:
        self.base = os.environ.get("PLATEFUL_URL", "http://127.0.0.1:8320").rstrip("/")
        self.user = os.environ.get("PLATEFUL_USER", "")
        self.password = os.environ.get("PLATEFUL_PASSWORD", "")
        self.token = os.environ.get("PLATEFUL_TOKEN", "").strip()
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.logged_in = False

    def _req(self, method: str, path: str, body=None, data: bytes | None = None, ctype: str | None = None,
             timeout: float = 60):
        headers = {"X-Plateful": "1", "Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        if body is not None:
            data = json.dumps(body).encode()
            ctype = "application/json"
        if ctype:
            headers["Content-Type"] = ctype
        req = urllib.request.Request(self.base + "/api" + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(req, timeout=timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                detail = json.loads(raw).get("detail")
            except Exception:  # noqa: BLE001
                detail = raw.decode(errors="replace")[:300]
            raise ApiError(e.code, detail) from None
        except urllib.error.URLError as e:
            raise ApiError(0, f"Server not reachable: {e.reason}") from None

    def login(self) -> None:
        if self.token:  # the token goes along with every request, no sign-in needed
            self.logged_in = True
            return
        if not self.user or not self.password:
            raise ApiError(0, "PLATEFUL_TOKEN or PLATEFUL_USER and PLATEFUL_PASSWORD are missing")
        self._req("POST", "/auth/login", {"username": self.user, "password": self.password, "remember": True})
        self.logged_in = True

    def call(self, method: str, path: str, body=None, **kw):
        if not self.logged_in:
            self.login()
        try:
            return self._req(method, path, body, **kw)
        except ApiError as e:
            if e.status == 401 and not self.token:
                self.login()
                return self._req(method, path, body, **kw)
            raise

    def upload(self, path: Path):
        boundary = uuid.uuid4().hex
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{path.name}\"\r\n"
                f"Content-Type: {ctype}\r\n\r\n").encode()
        data = head + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        return self.call("POST", "/files", data=data, ctype=f"multipart/form-data; boundary={boundary}", timeout=600)


class ApiError(Exception):
    def __init__(self, status: int, detail) -> None:
        super().__init__(f"{status}: {detail}")
        self.status = status
        self.detail = detail


api = Api()


# --- Tools -------------------------------------------------------------------------

def _printer_summary(p: dict) -> dict:
    s = p.get("state") or {}
    return {
        "id": p["id"], "name": p["name"], "model": p["model"], "status": s.get("status"),
        "stage": s.get("stage"), "progress": s.get("progress"), "remaining_seconds": s.get("remaining"),
        "job": s.get("job_name") or s.get("job_file"), "plate_clear": p.get("plate_clear"),
        "build_plate": (p.get("settings") or {}).get("plate"),
        "tools": [{"index": t["index"], "label": t["label"], "type": t.get("type"), "color": t.get("color"),
                   "empty": t.get("empty"), "loaded": t.get("loaded")} for t in s.get("tools") or []],
    }


def t_list_printers(_args):
    return [_printer_summary(p) for p in api.call("GET", "/printers")["printers"]]


def t_list_files(args):
    files = api.call("GET", "/files")["files"][: int(args.get("limit") or 20)]
    return [{"id": f["id"], "name": f["name"], "created_at": f["created_at"],
             "colors": [x.get("color") for x in (f.get("analysis") or {}).get("filaments") or []],
             "has_creator_settings": (f.get("analysis") or {}).get("creator_settings")} for f in files]


def t_upload_file(args):
    p = Path(os.path.expanduser(args["path"]))
    if not p.is_file():
        raise ApiError(0, f"File not found: {p}")
    f = api.upload(p)
    a = f.get("analysis") or {}
    return {"id": f["id"], "name": f["name"], "filaments": a.get("filaments"),
            "plates": [x.get("index") for x in a.get("plates") or []],
            "has_creator_settings": a.get("creator_settings"), "creator_printer": a.get("creator_printer")}


def t_slice(args):
    body = {"file_id": args["file_id"], "printer_id": args["printer_id"], "plate": args.get("plate", 1),
            "use_creator": bool(args.get("use_creator", False)),
            "basic": {k: args[k] for k in ("quality", "supports", "adhesion", "strength") if args.get(k)},
            "mapping": args.get("mapping") or [], "swap": args.get("swap", True) is not False}
    if args.get("build_plate"):
        body["plate_type"] = args["build_plate"]
    if not body["mapping"]:
        body["mapping"] = _auto_mapping(args["file_id"], args["printer_id"])
    s = api.call("POST", "/slices", body)
    deadline = time.time() + float(args.get("wait_seconds") or 600)
    while s["status"] not in ("done", "failed", "cancelled") and time.time() < deadline:
        time.sleep(2)
        s = api.call("GET", f"/slices/{s['id']}")
    r = s.get("result") or {}
    out = {"slice_id": s["id"], "status": s["status"], "mapping": s["params"].get("mapping"),
           "filament_profiles": s["params"].get("filaments")}
    if s["status"] == "done":
        out.update({"print_minutes": round((r.get("seconds") or 0) / 60), "grams_total": r.get("grams_total"),
                    "grams_per_filament": r.get("grams"), "layers": r.get("layers"), "height_mm": r.get("height")})
        out.update(_swap_info(s, _slot_labels(args["printer_id"])))
    elif s.get("error"):
        out["error"] = s["error"]
    return out


def _slot_labels(printer_id: int) -> dict[int, str]:
    """Tool index → the slot's name as the printer and Plateful show it (index + 1 if unknown)."""
    try:
        p = api.call("GET", f"/printers/{printer_id}")
    except ApiError:
        return {}
    return {t["index"]: str(t["label"]) for t in (p.get("state") or {}).get("tools") or [] if t.get("label")}


def _slot(tool, labels: dict[int, str]) -> dict:
    return {"tool_index": tool, "slot": labels.get(tool) or (str(tool + 1) if isinstance(tool, int) else None)}


def _swap_info(s: dict, labels: dict[int, str]) -> dict:
    """Spool swaps of a finished slice and the warnings about colours on one slot, for the AI to tell the user."""
    out: dict = {}
    result = s.get("result") or {}
    warnings = [_warning_text(w, labels) for w in result.get("warnings") or []
                if w.get("code") in ("shared_slot", "bed_unsuitable")]
    if warnings:
        out["warnings"] = warnings
    try:
        r = api.call("GET", f"/slices/{s['id']}/swaps")
    except ApiError:
        return out
    plan = r.get("plan")
    if plan and (plan.get("swaps") or plan.get("conflicts")):
        out["swap_plan"] = {
            "swaps": [{"n": x.get("n"), "pause_at_layer": x.get("pause"), **_slot(x.get("tool"), labels),
                       "from_color": x.get("from_color"), "to_color": x.get("to_color"), "type": x.get("type"),
                       "swap_while_printing": x.get("live")} for x in plan.get("swaps") or []],
            "conflicts": [{"kind": c.get("kind"), **_slot(c.get("tool"), labels), "filaments": [c.get("a"), c.get("b")],
                           "colors": [c.get("a_color"), c.get("b_color")], "layers": [c.get("from"), c.get("to")]}
                          for c in plan.get("conflicts") or []],
            "start": [{**_slot(x.get("tool"), labels), "needs_color": x.get("color"), "loaded_ok": x.get("ok")}
                      for x in plan.get("start") or []],
        }
        if r.get("suggestion"):
            out["swap_plan"]["mapping_without_conflicts"] = r["suggestion"]
    return out


def _warning_text(w: dict, labels: dict[int, str]) -> str:
    if w.get("code") == "bed_unsuitable":
        fils = ", ".join(str(i + 1) for i in w.get("filaments") or [])
        return (f"The filament profile of filament {fils} marks the {w.get('plate')} plate as unsuitable. Plateful heats "
                "the bed to the filament's usual temperature (at most what the plate is made for); suggest another "
                "plate or glue stick.")
    slots = "; ".join(f"slot {_slot(x.get('tool'), labels)['slot']}: "
                      + ", ".join(c or "?" for c in x.get("colors") or []) for x in w.get("slots") or [])
    return ("Different colours share one slot and the spool is not swapped during the print, so they all print "
            f"in the colour of the loaded spool ({slots}).")


def _auto_mapping(file_id: int, printer_id: int) -> list[int]:
    f = api.call("GET", f"/files/{file_id}")
    p = api.call("GET", f"/printers/{printer_id}")
    tools = [t for t in (p.get("state") or {}).get("tools") or [] if not t.get("empty") and (t.get("type") or t.get("color"))]
    fil = (f.get("analysis") or {}).get("filaments") or [{}]
    if len(fil) > 1 and any(t["index"] != 254 for t in tools):
        tools = [t for t in tools if t["index"] != 254]
    if not tools:
        return [0] * len(fil)

    def rgb(h):
        h = (h or "").lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if len(h) >= 6 else None

    def dist(a, b):
        x, y = rgb(a), rgb(b)
        return sum((u - v) ** 2 for u, v in zip(x, y)) if x and y else 10 ** 9

    out = []
    for f_ in fil:
        best = min(tools, key=lambda t: dist(f_.get("color"), t.get("color"))
                   + (0 if not f_.get("type") or not t.get("type") or f_["type"] == t["type"] else 10 ** 6))
        out.append(best["index"])
    return out


def t_send(args):
    action = args.get("action", "print")
    if action == "print" and args.get("user_confirmed") is not True:
        raise ApiError(0, "Starting a print needs user_confirmed=true. Ask the user explicitly first.")
    body = {"slice_id": args["slice_id"], "action": action,
            "plate_confirmed": bool(args.get("plate_is_clear", False)), "options": args.get("options") or {}}
    j = api.call("POST", "/jobs", body)
    out = {"job_id": j["id"], "status": j["status"], "printer_id": j["printer_id"], "name": j["name"]}
    swaps = (j.get("options") or {}).get("swaps")
    labels = _slot_labels(j["printer_id"]) if swaps or j.get("warnings") else {}
    if swaps:
        out["swaps"] = [{"n": x.get("n"), "pause_at_layer": x.get("pause"), **_slot(x.get("tool"), labels),
                         "from_color": x.get("from_color"), "to_color": x.get("to_color")} for x in swaps]
    if j.get("warnings"):
        out["warnings"] = [_warning_text(w, labels) for w in j["warnings"]]
    return out


def t_printer_action(args):
    if args["action"] == "cancel" and args.get("user_confirmed") is not True:
        raise ApiError(0, "Cancelling needs user_confirmed=true. Ask the user explicitly first.")
    api.call("POST", f"/printers/{args['printer_id']}/action", {"action": args["action"]})
    return {"ok": True}


def t_queue(args):
    q = f"?printer_id={int(args['printer_id'])}" if args.get("printer_id") else ""
    return [{"job_id": j["id"], "printer_id": j["printer_id"], "name": j["name"], "status": j["status"],
             "error": j.get("error"), "created_at": j["created_at"]} for j in api.call("GET", "/jobs" + q)["jobs"]]


TOOLS = {
    "list_printers": (t_list_printers, "All printers with live state, loaded spools (tools) and whether the plate is clear.",
                      {"type": "object", "properties": {}}),
    "list_files": (t_list_files, "Recently uploaded models in Plateful.",
                   {"type": "object", "properties": {"limit": {"type": "integer", "default": 20}}}),
    "upload_file": (t_upload_file, "Upload a local STL, 3MF or OBJ file to Plateful. Returns the file_id and the model's colours.",
                    {"type": "object", "required": ["path"], "properties": {"path": {"type": "string"}}}),
    "slice": (t_slice,
              "Prepare (slice) a model for a printer and wait for the result: print time, grams. "
              "mapping = tool/slot index per model colour (empty = automatic by colour). "
              "use_creator = take the settings from the 3MF. "
              "swap (default true) = when several different colours share one slot, the printer pauses and the "
              "user swaps the spool during the print (if the printer offers it); the result then has swap_plan "
              "(swaps with layer, slot, old → new colour, conflicts; slot = the name the printer shows, "
              "tool_index = the index used in mapping). The start colours must be loaded first. With conflicts "
              "the start is refused: slice again with mapping_without_conflicts, another mapping or swap=false. "
              "warnings = colours that will print in the loaded spool's colour instead: tell the user before "
              "printing.",
              {"type": "object", "required": ["file_id", "printer_id"], "properties": {
                  "file_id": {"type": "integer"}, "printer_id": {"type": "integer"},
                  "plate": {"type": "integer", "default": 1},
                  "use_creator": {"type": "boolean", "default": False},
                  "quality": {"type": "string", "enum": ["fast", "standard", "fine"]},
                  "supports": {"type": "string", "enum": ["off", "auto", "everywhere"]},
                  "adhesion": {"type": "string", "enum": ["auto", "on", "off"]},
                  "strength": {"type": "string", "enum": ["light", "normal", "strong"]},
                  "build_plate": {"type": "string", "enum": ["textured", "smooth", "shimmer", "supertack", "cool", "engineering"]},
                  "mapping": {"type": "array", "items": {"type": "integer"}},
                  "swap": {"type": "boolean", "default": True},
                  "wait_seconds": {"type": "number", "default": 600}}}),
    "send_to_printer": (t_send,
                        "Send a sliced job to the printer. action: print (print now), queue (add to the queue), "
                        "upload (only upload). For print ask the user FIRST and set user_confirmed=true. "
                        "plate_is_clear=true only if the user confirmed that the build plate is clear. "
                        "The result lists the planned spool swaps and warnings to pass on to the user.",
                        {"type": "object", "required": ["slice_id"], "properties": {
                            "slice_id": {"type": "integer"},
                            "action": {"type": "string", "enum": ["print", "queue", "upload"], "default": "print"},
                            "user_confirmed": {"type": "boolean"},
                            "plate_is_clear": {"type": "boolean"},
                            "options": {"type": "object", "properties": {
                                "bed_level": {"type": "boolean"}, "flow_cali": {"type": "boolean"},
                                "timelapse": {"type": "boolean"}}}}}),
    "printer_action": (t_printer_action, "Pause, resume or cancel the running print (cancel only with user_confirmed=true).",
                       {"type": "object", "required": ["printer_id", "action"], "properties": {
                           "printer_id": {"type": "integer"},
                           "action": {"type": "string", "enum": ["pause", "resume", "cancel"]},
                           "user_confirmed": {"type": "boolean"}}}),
    "list_jobs": (t_queue, "Queue and recent jobs, optionally for one printer.",
                  {"type": "object", "properties": {"printer_id": {"type": "integer"}}}),
}


# --- JSON-RPC over stdio ---------------------------------------------------------------

def handle(msg: dict) -> dict | None:
    mid = msg.get("id")
    method = msg.get("method")
    if mid is None:
        return None  # Benachrichtigung
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": (msg.get("params") or {}).get("protocolVersion") or PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "plateful", "version": VERSION},
            "instructions": "Plateful controls the user's 3D printers. Only start prints with the user's explicit consent; "
                            "before that, state print time, grams and colour mapping."}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": [
            {"name": n, "description": d, "inputSchema": s} for n, (_, d, s) in TOOLS.items()]}}
    if method == "tools/call":
        p = msg.get("params") or {}
        tool = TOOLS.get(p.get("name"))
        if not tool:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "unknown tool"}}
        try:
            out = tool[0](p.get("arguments") or {})
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=1)}]}}
        except ApiError as e:
            text = json.dumps(e.detail, ensure_ascii=False) if not isinstance(e.detail, str) else e.detail
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "isError": True, "content": [{"type": "text", "text": f"Error ({e.status}): {text}"}]}}
        except (KeyError, ValueError, TypeError) as e:
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "isError": True, "content": [{"type": "text", "text": f"Invalid input: {e}"}]}}
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unbekannt: {method}"}}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        reply = handle(msg)
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
