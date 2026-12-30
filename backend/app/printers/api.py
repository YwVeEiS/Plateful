"""API: add, find, view and control printers."""

from __future__ import annotations

import json
import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from .. import config, db, dispatch, push, userprofiles
from ..auth import admin_user, current_user
from ..cameras import MAX_FPS, STREAM_FPS, CameraError, mjpeg_response_iter, relay
from ..db import get_db, row, transaction
from ..engine import catalog, machines, nozzle, slicer
from ..engine.profiles import ProfileError, first_value
from . import anycubic, bambu, discovery, errors, moonraker, prusalink, slots
from .base import PrinterError
from .manager import capabilities_for, load_row, manager

router = APIRouter(prefix="/api", tags=["printers"])


def printer_error(e: PrinterError, status: int = 409) -> HTTPException:
    return HTTPException(status, {"code": e.code, "detail": e.detail, **e.extra})


def _model_public(m: dict, mid: str) -> dict:
    return {
        "auto_flow": catalog.auto_flow_dynamics(mid),
        "label": m["label"],
        "machine": m["machine"],
        "protocol": m["protocol"],
        "plates": m["plates"],
        "default_plate": m["default_plate"],
        "tools": m["tools"],
        "vendor": m.get("vendor"),
        "nozzle": m.get("nozzle") or "0.4",
        # what a printer of this model can do before it's connected (/api/printers has the connected one's)
        "capabilities": capabilities_for({"model": mid, "protocol": m["protocol"]}),
    }


@router.get("/catalog")
def get_catalog(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Built-in models plus the ones the configured printers and the imported printer profiles use."""
    ids = list(catalog.MODELS)
    ids += [r["model"] for r in conn.execute("SELECT DISTINCT model FROM printers")]
    ids += [machines.USER + str(r["id"]) for r in conn.execute("SELECT id FROM user_profiles WHERE kind = 'machine'")]
    models = {}
    for mid in dict.fromkeys(ids):
        try:
            models[mid] = _model_public(catalog.model(mid), mid)
        except (KeyError, ProfileError):
            continue
    return {
        "models": models,
        "qualities": catalog.QUALITIES,
        "supports": catalog.SUPPORTS,
        "adhesion": catalog.ADHESION,
        "strength": catalog.STRENGTH,
        "basic_defaults": catalog.BASIC_DEFAULTS,
    }


@router.get("/printers/{printer_id}/system-profiles")
def system_profiles(printer_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Orca's process and filament profiles that fit this printer, for picking them when preparing a print."""
    prow = load_row(conn, printer_id)
    if not prow:
        raise HTTPException(404, {"code": "printer_not_found"})
    lib = slicer.library()
    try:
        m = catalog.model(prow["model"])
        return {"processes": catalog.system_processes(lib, m), "filaments": catalog.system_filaments(lib, m)}
    except (KeyError, ProfileError) as e:
        raise HTTPException(503, {"code": "profile_missing", "detail": str(e)}) from None


@router.get("/catalog/machines")
def list_machines(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Every printer the slicer knows (one entry per nozzle size) and the imported printer profiles,
    for the model picker."""
    try:
        system = machines.machine_list(slicer.library())
    except ProfileError as e:
        raise HTTPException(503, {"code": "profile_missing", "detail": str(e)}) from None
    builtin = {m["machine"]: k for k, m in catalog.MODELS.items()}
    out = [{**x, "id": builtin.get(x["label"], x["id"])} for x in system]
    own = []
    for r in conn.execute("SELECT id, name FROM user_profiles WHERE kind = 'machine' ORDER BY name COLLATE NOCASE"):
        mid = machines.USER + str(r["id"])
        try:
            m = catalog.model(mid)
        except (KeyError, ProfileError):
            continue
        own.append(
            {
                "id": mid,
                "label": r["name"],
                "vendor": m["vendor"],
                "model": r["name"],
                "nozzle": m.get("nozzle") or "",
                "protocol": m["protocol"],
                "own": True,
            }
        )
    return {"machines": own + out}


@router.get("/printers")
def list_printers(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    # thumbnail: preview image of the current or last print can be fetched (for other programs)
    return {"printers": [{**p, "thumbnail": _thumb_path(conn, p["id"]) is not None} for p in manager.all_public()]}


@router.get("/printers/{printer_id}")
def get_printer(printer_id: int, user: dict = Depends(current_user)):
    p = manager.public(printer_id)
    if not p:
        raise HTTPException(404, {"code": "printer_not_found"})
    return p


@router.get("/printers/{printer_id}/explain")
def explain_report(printer_id: int, lang: str = "de", user: dict = Depends(current_user)):
    """What the printer reports while paused or on an error, explained (HMS codes, Klipper messages)."""
    p = manager.public(printer_id)
    if not p:
        raise HTTPException(404, {"code": "printer_not_found"})
    return errors.explain(p.get("state") or {}, p.get("protocol") or "", p.get("serial"), lang)


@router.post("/printers/discover")
async def discover(user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    found = await discovery.discover()
    known = {(r["host"], r["serial"]) for r in conn.execute("SELECT host, serial FROM printers")}
    known_hosts = {h for h, _ in known}
    known_serials = {s for _, s in known if s}
    for f in found:
        f["known"] = f["host"] in known_hosts or (f.get("serial") in known_serials if f.get("serial") else False)
    return {"found": found}


class PrinterIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    model: str
    host: str = Field(min_length=3, max_length=120)
    port: int | None = Field(default=None, ge=1, le=65535)
    serial: str | None = Field(default=None, max_length=40)
    access_code: str | None = Field(default=None, max_length=40)
    # another way to reach this model: "moonraker" for an Anycubic LAN printer running Rinkhals
    protocol: str | None = Field(default=None, max_length=20)


def _protocol(body: PrinterIn) -> str:
    proto = catalog.model(body.model)["protocol"]
    if body.protocol and body.protocol != proto:
        if body.protocol not in machines.protocols_for(proto):
            raise HTTPException(400, {"code": "model_protocol"})
        return body.protocol
    return proto


async def _check(body: PrinterIn) -> None:
    proto = _protocol(body)
    if proto == "bambu":
        if not body.serial or not body.access_code:
            raise HTTPException(400, {"code": "missing_access"})
        try:
            await bambu.probe(body.host, body.serial, body.access_code)
        except PrinterError as e:
            raise printer_error(e, 400) from None
    elif proto == "prusalink":
        if not body.access_code:
            raise HTTPException(400, {"code": "missing_password"})
        try:
            found = await prusalink.probe(body.host, body.access_code, body.port)
        except PrinterError as e:
            raise printer_error(e, 400) from None
        if not found:
            raise HTTPException(400, {"code": "printer_unreachable"})
    elif proto == "anycubic":
        try:
            await anycubic.handshake(body.host.strip())  # LAN Mode on and the sign-in works
        except PrinterError as e:
            raise printer_error(e, 400) from None
    else:
        if not await moonraker.probe(body.host, body.port or 7125):
            raise HTTPException(400, {"code": "printer_unreachable"})


@router.post("/printers")
async def add_printer(body: PrinterIn, user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    if not catalog.known(body.model):
        raise HTTPException(400, {"code": "model_unknown"})
    await _check(body)
    m = catalog.model(body.model)
    # failure detection: on and pausing for new printers when an ML API is set up (existing ones keep theirs)
    detect = {
        "on": bool((db.get_app_settings(conn).get("detect_url") or "").strip()),
        "action": "pause",
        "sensitivity": "normal",
    }
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO printers(name, model, protocol, host, port, serial, access_code, settings, sort) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, (SELECT COALESCE(MAX(sort), 0) + 1 FROM printers))",
            (
                body.name.strip(),
                body.model,
                _protocol(body),
                body.host.strip(),
                body.port,
                body.serial,
                body.access_code,
                json.dumps({"plate": m["default_plate"], "detect": detect}),
            ),
        )
        pid = cur.lastrowid
    assert pid is not None  # set by the INSERT
    await manager.reload(pid)
    return manager.public(pid)


class PrinterPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    host: str | None = Field(default=None, min_length=3, max_length=120)
    access_code: str | None = Field(default=None, max_length=40)
    plate: str | None = None
    model: str | None = Field(default=None, max_length=300)  # e.g. another nozzle size
    nozzle_type: str | None = None  # brass / stainless_steel / hardened_steel, "" = as reported / profile
    power_w: int | None = Field(default=None, ge=0, le=3000)  # power while printing, 0 = model default
    auto_start: bool | None = None  # queue across printers: start the next fitting order once the plate is clear
    lanes: int | None = Field(default=None, ge=0, le=16)  # Klipper: filament lanes set by hand, 0 = automatic
    adaptive_mesh: bool | None = None  # Klipper: probe the bed only where the first layer lies (engine/bedmesh.py)


@router.patch("/printers/{printer_id}")
async def patch_printer(
    printer_id: int, body: PrinterPatch, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    row = load_row(conn, printer_id)
    if not row:
        raise HTTPException(404, {"code": "printer_not_found"})
    connection_change = body.name is not None or body.host is not None or body.access_code is not None
    if connection_change and user["role"] != "admin":
        raise HTTPException(403, {"code": "admin_only"})
    settings = row["settings"]
    model_id = row["model"]
    if body.model is not None and body.model != row["model"]:
        if user["role"] != "admin":
            raise HTTPException(403, {"code": "admin_only"})
        if not catalog.known(body.model):
            raise HTTPException(400, {"code": "model_unknown"})
        if row["protocol"] not in machines.protocols_for(catalog.model(body.model)["protocol"]):
            raise HTTPException(400, {"code": "model_protocol"})
        model_id = body.model
        plates = catalog.model(model_id)["plates"]
        if settings.get("plate") not in plates:
            settings["plate"] = catalog.model(model_id)["default_plate"]
    if body.nozzle_type is not None and body.nozzle_type != settings.get("nozzle_type", ""):
        if user["role"] != "admin":
            raise HTTPException(403, {"code": "admin_only"})
        if body.nozzle_type and body.nozzle_type not in nozzle.TYPES:
            raise HTTPException(400, {"code": "nozzle_unknown"})
        if body.nozzle_type:
            settings["nozzle_type"] = body.nozzle_type
        else:
            settings.pop("nozzle_type", None)
    if body.power_w is not None and body.power_w != settings.get("power_w", 0):
        if user["role"] != "admin":
            raise HTTPException(403, {"code": "admin_only"})
        if body.power_w:
            settings["power_w"] = body.power_w
        else:
            settings.pop("power_w", None)
    if body.auto_start is not None and body.auto_start != bool(settings.get("auto_start")):
        if user["role"] != "admin":
            raise HTTPException(403, {"code": "admin_only"})
        if body.auto_start:
            settings["auto_start"] = True
        else:
            settings.pop("auto_start", None)
    if body.adaptive_mesh is not None and body.adaptive_mesh != (settings.get("adaptive_mesh", True) is not False):
        if user["role"] != "admin":
            raise HTTPException(403, {"code": "admin_only"})
        if body.adaptive_mesh:  # on is the default: only "off" is stored
            settings.pop("adaptive_mesh", None)
        else:
            settings["adaptive_mesh"] = False
    lanes_changed = body.lanes is not None and body.lanes != settings.get("lanes", 0)
    if lanes_changed:
        if user["role"] != "admin":
            raise HTTPException(403, {"code": "admin_only"})
        # not the U1 either: it reports its slots itself
        if not capabilities_for({**row, "model": model_id}, manager.adapters.get(printer_id))["manual_lanes"]:
            raise HTTPException(400, {"code": "not_supported"})
        if body.lanes:
            settings["lanes"] = body.lanes
        else:
            settings.pop("lanes", None)
    if body.plate is not None:
        if body.plate not in catalog.model(model_id)["plates"]:
            raise HTTPException(400, {"code": "plate_unknown"})
        settings["plate"] = body.plate
    with transaction(conn):
        conn.execute(
            "UPDATE printers SET name = COALESCE(?, name), host = COALESCE(?, host), "
            "access_code = COALESCE(?, access_code), model = ?, settings = ? WHERE id = ?",
            (body.name, body.host, body.access_code or None, model_id, json.dumps(settings), printer_id),
        )
    if body.host is not None or body.access_code or model_id != row["model"]:
        await manager.reload(printer_id)
    else:
        manager.update_settings(printer_id, settings)
        if body.name is not None:
            manager.rows[printer_id]["name"] = body.name
        await manager._send(printer_id)
        if lanes_changed and printer_id in manager.adapters:
            await manager.adapters[printer_id].settings_changed()
    if body.auto_start:
        dispatch.kick()
    return manager.public(printer_id)


@router.get("/printers/{printer_id}/nozzle")
def printer_nozzle(printer_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Nozzle as profile, printer and setting see it, plus the model for the reported size if it differs."""
    prow = load_row(conn, printer_id)
    if not prow:
        raise HTTPException(404, {"code": "printer_not_found"})
    a = manager.adapters.get(printer_id)
    reported = (a.state.get("nozzle") if a else None) or None
    lib = slicer.library()
    try:
        m = catalog.model(prow["model"])
        flat = m.get("machine_flat") or lib.flat("machine", m["machine"], m["vendor"])
    except (KeyError, ProfileError):
        flat = {}
    profile_type = str(first_value(flat.get("nozzle_type")) or "") or None
    suggest = nozzle.variant(lib, prow["model"], reported["diameter"] if reported else None)
    return {
        "profile": {
            "diameter": str(first_value(flat.get("nozzle_diameter")) or "") or None,
            "type": profile_type if profile_type in nozzle.TYPES else None,
        },
        "reported": reported,
        "setting": prow["settings"].get("nozzle_type"),
        "effective": nozzle.effective_type(prow["settings"], a.state if a else None)
        or (profile_type if profile_type in nozzle.TYPES else None),
        "suggest": ({"model": suggest, "label": catalog.model(suggest)["label"]} if suggest else None),
    }


@router.delete("/printers/{printer_id}")
async def delete_printer(printer_id: int, user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    with transaction(conn):
        conn.execute("DELETE FROM printers WHERE id = ?", (printer_id,))
    relay.drop(f"{printer_id}/")
    await manager.reload(printer_id)
    return {"ok": True}


class ActionIn(BaseModel):
    action: str


@router.post("/printers/{printer_id}/action")
async def printer_action(printer_id: int, body: ActionIn, user: dict = Depends(current_user)):
    a = manager.adapters.get(printer_id)
    if not a:
        raise HTTPException(404, {"code": "printer_not_found"})
    if body.action == "pause":
        push.manual_pause[printer_id] = time.time()
    try:
        await a.command(body.action)
    except PrinterError as e:
        raise printer_error(e) from None
    return {"ok": True}


class ControlIn(BaseModel):
    kind: str
    args: dict = Field(default_factory=dict)


@router.post("/printers/{printer_id}/control")
async def printer_control(printer_id: int, body: ControlIn, user: dict = Depends(current_user)):
    """Light, temperatures, speed, fans, axes, filament, G-code, macros."""
    a = manager.adapters.get(printer_id)
    if not a:
        raise HTTPException(404, {"code": "printer_not_found"})
    try:
        await a.control(body.kind, body.args)
    except PrinterError as e:
        raise printer_error(e) from None
    return {"ok": True}


@router.get("/printers/{printer_id}/macros")
async def printer_macros(printer_id: int, user: dict = Depends(current_user)):
    a = manager.adapters.get(printer_id)
    if not a:
        raise HTTPException(404, {"code": "printer_not_found"})
    return {"macros": await a.macros()}


@router.get("/printers/{printer_id}/console")
async def printer_console(printer_id: int, user: dict = Depends(current_user)):
    a = manager.adapters.get(printer_id)
    if not a:
        raise HTTPException(404, {"code": "printer_not_found"})
    return {"lines": await a.console()}


# --- Cameras ------------------------------------------------------------------------


def _feed(printer_id: int, cam: str):
    src = manager.camera_source(printer_id, cam)
    if not src:
        raise HTTPException(404, {"code": "camera_not_found"})
    return relay.feed(f"{printer_id}/{cam}", src)


@router.get("/printers/{printer_id}/cameras/{cam}/snapshot.jpg")
async def camera_snapshot(printer_id: int, cam: str, user: dict = Depends(current_user)):
    try:
        jpg = await _feed(printer_id, cam).snapshot()
    except CameraError as e:
        raise HTTPException(503, {"code": str(e)}) from None
    return Response(jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/printers/{printer_id}/cameras/{cam}/stream.mjpeg")
async def camera_stream(
    printer_id: int,
    cam: str,
    fps: float = Query(STREAM_FPS, ge=0.2, le=MAX_FPS),
    raw: bool = False,
    user: dict = Depends(current_user),
):
    """MJPEG stream through the relay; `fps` caps the rate for this viewer (the web app asks for less on mobile data).
    `raw=1`: the same bytes as application/octet-stream for readers with fetch. WebKit (Safari, the Mac app) rejects
    a multipart/x-mixed-replace answer to fetch ("Load failed"); an <img> on the stream needs the multipart type."""
    feed = _feed(printer_id, cam)
    return StreamingResponse(
        mjpeg_response_iter(feed, fps),
        media_type="application/octet-stream" if raw else "multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


class CameraIn(BaseModel):
    name: str = Field(default="", max_length=40)
    url: str = Field(min_length=8, max_length=500)
    kind: str = "mjpeg"


class CamerasIn(BaseModel):
    cameras: list[CameraIn] = Field(max_length=6)


@router.put("/printers/{printer_id}/cameras")
async def set_cameras(
    printer_id: int, body: CamerasIn, user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)
):
    r = load_row(conn, printer_id)
    if not r:
        raise HTTPException(404, {"code": "printer_not_found"})
    cams = []
    for c in body.cameras:
        if c.kind not in ("mjpeg", "snapshot") or not c.url.startswith(("http://", "https://")):
            raise HTTPException(400, {"code": "camera_invalid"})
        cams.append({"name": c.name.strip(), "url": c.url.strip(), "kind": c.kind})
    settings = r["settings"]
    settings["cameras"] = cams
    with transaction(conn):
        conn.execute("UPDATE printers SET settings = ? WHERE id = ?", (json.dumps(settings), printer_id))
    manager.update_settings(printer_id, settings)
    relay.drop(f"{printer_id}/")
    await manager._send(printer_id)
    return manager.public(printer_id)


@router.get("/printers/{printer_id}/cameras")
def get_cameras(printer_id: int, user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    r = load_row(conn, printer_id)
    if not r:
        raise HTTPException(404, {"code": "printer_not_found"})
    return {"cameras": r["settings"].get("cameras") or []}


def _thumb_path(conn: sqlite3.Connection, printer_id: int):
    j = row(
        conn.execute(
            "SELECT slice_id FROM jobs WHERE printer_id = ? AND status IN ('printing', 'done') "
            "ORDER BY COALESCE(started_at, created_at) DESC, id DESC LIMIT 1",
            (printer_id,),
        )
    )
    p = config.SLICES_DIR / str(j["slice_id"]) / "thumb.png" if j else None
    return p if p and p.exists() else None


@router.get("/printers/{printer_id}/thumbnail.png")
def job_thumbnail(printer_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Preview image of the current or last print, if it came from Plateful."""
    p = _thumb_path(conn, printer_id)
    if not p:
        raise HTTPException(404, {"code": "no_thumbnail"})
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "no-cache"})


@router.post("/printers/{printer_id}/clear")
async def plate_cleared(
    printer_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """ "Plate is clear": the last finished print has been removed."""
    row = load_row(conn, printer_id)
    a = manager.adapters.get(printer_id)
    if not row or not a:
        raise HTTPException(404, {"code": "printer_not_found"})
    settings = row["settings"]
    settings["cleared"] = a.state.get("job_file")
    with transaction(conn):
        conn.execute("UPDATE printers SET settings = ? WHERE id = ?", (json.dumps(settings), printer_id))
    manager.update_settings(printer_id, settings)
    await manager._send(printer_id)
    dispatch.kick()  # an order may wait for this plate (queue across printers)
    return manager.public(printer_id)


# --- Filament per slot set by hand (slots.py) -------------------------------------------


class SlotIn(BaseModel):
    type: str = Field(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9+\-]+$")
    color: str = Field(pattern=r"^#?[0-9A-Fa-f]{6}$")
    sub_type: str | None = Field(default=None, max_length=32)
    vendor: str | None = Field(default=None, max_length=40)
    profile_name: str | None = Field(default=None, max_length=300)  # Orca filament profile
    profile_id: int | None = Field(default=None, ge=1)  # own filament profile
    to_printer: bool = True  # also set it at the printer


def _slot_profile(conn, prow: dict, body: SlotIn) -> tuple[dict | None, dict]:
    """→ (profile reference for the entry, info for the printer: temp_min/max, bambu_id)."""

    if body.profile_id:
        flat, info = userprofiles.resolve(conn, body.profile_id, "filament", prow["model"])
        ref = {"id": info["id"], "name": info["name"]}
    elif body.profile_name:
        m = catalog.model(prow["model"])
        lib = slicer.library()
        if body.profile_name not in {x["name"] for x in catalog.system_filaments(lib, m)}:
            raise HTTPException(400, {"code": "profile_unknown"})
        flat = lib.flat("filament", body.profile_name)
        ref = {"name": body.profile_name}
    else:
        return None, {}
    return ref, {
        "temp_min": first_value(flat.get("nozzle_temperature_range_low")),
        "temp_max": first_value(flat.get("nozzle_temperature_range_high")),
        "bambu_id": str(flat.get("filament_id") or "") or None,
    }


@router.put("/printers/{printer_id}/slots/{index}")
async def set_slot(
    printer_id: int,
    index: int,
    body: SlotIn,
    user: dict = Depends(current_user),
    conn: sqlite3.Connection = Depends(get_db),
):
    """Set the filament of a tool or AMS slot by hand; with to_printer also at the printer (Bambu, U1)."""
    prow = load_row(conn, printer_id)
    a = manager.adapters.get(printer_id)
    if not prow or not a:
        raise HTTPException(404, {"code": "printer_not_found"})
    tool = next((t for t in a.reported_tools if t.get("index") == index), None)
    if not tool:
        raise HTTPException(404, {"code": "tool_not_found"})
    try:
        ref, info = _slot_profile(conn, prow, body)
    except (KeyError, ProfileError) as e:
        raise HTTPException(503, {"code": "profile_missing", "detail": str(e)}) from None
    entry = {
        "type": body.type.strip().upper(),
        "color": "#" + body.color.lstrip("#").upper(),
        "sub_type": (body.sub_type or "").strip() or None,
        "vendor": (body.vendor or "").strip() or None,
        "profile": ref,
        "fp": slots.fingerprint(tool),
    }
    printer = None
    if body.to_printer:
        try:
            await a.set_filament(index, entry, info)
            printer = "ok"
        except PrinterError as e:
            printer = e.code
    settings = prow["settings"]
    settings.setdefault("slots", {})[str(index)] = entry
    await manager.save_settings(conn, printer_id, settings)
    return {"printer": printer, "state": manager.public(printer_id)}


@router.delete("/printers/{printer_id}/slots/{index}")
async def reset_slot(
    printer_id: int, index: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Forget the filament set by hand (what the printer reports applies again)."""
    prow = load_row(conn, printer_id)
    if not prow or printer_id not in manager.adapters:
        raise HTTPException(404, {"code": "printer_not_found"})
    settings = prow["settings"]
    (settings.get("slots") or {}).pop(str(index), None)
    await manager.save_settings(conn, printer_id, settings)
    return {"state": manager.public(printer_id)}
