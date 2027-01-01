"""Slice jobs on the server: request → prepared job (calibration, profiles, edits) → Orca in the background,
then the chained start ("then"); slice results, previews and layers."""

from __future__ import annotations

import asyncio
import base64
import binascii
import dataclasses
import gzip
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from .. import calibration, config, db, push, userprofiles
from ..auth import current_user
from ..db import get_db, row, rows, transaction
from ..engine import catalog, device, layers, nozzle, scene, slicer
from ..engine.catalog import filament_choice, filament_profiles
from ..engine.profiles import PROFILE_ERRORS
from ..live import hub
from ..printers.manager import load_row, manager
from ..printers.matching import SIMILAR, color_distance
from ..store import (
    model_path,
)
from ..store import own_file as _get_file
from ..store import own_slice as _get_slice
from . import jobs
from .common import _now, _slice_tasks, log

router = APIRouter(prefix="/api", tags=["printing"])


class ThenIn(BaseModel):
    """What happens after slicing ("Print" in one step): the server starts the job itself."""

    action: Literal["print", "queue", "upload"] = "print"
    plate_confirmed: bool = False
    options: dict = Field(default_factory=dict)


class SliceIn(BaseModel):
    file_id: int
    printer_id: int
    plate: int = Field(default=1, ge=1, le=200)
    use_creator: bool = False
    basic: dict = Field(default_factory=dict)
    advanced: dict = Field(default_factory=dict)  # Orca values (catalog.ADVANCED), only what changed
    plate_type: str | None = None
    mapping: list[int] = Field(default_factory=list)  # tool/slot per filament of the model
    thumbnail: str | None = None  # data:image/png;base64,…
    edit: list[dict] | None = None  # edit in 3D (engine/scene.py)
    extra_plates: list[int] = Field(default_factory=list, max_length=50)  # further plates from the same run
    # many copies: one edit of its own per further plate (only with edit), identical ones are sliced once
    extra_edits: list[list[dict]] = Field(default_factory=list, max_length=50)
    paint: list[dict] | None = None  # painting (engine/scene.py clean_paint); STL/OBJ only with edit
    parts: dict | None = None  # parts and height ranges per source (scene.clean_parts), only with edit
    mixes: list[dict] = Field(default_factory=list, max_length=8)  # Mischfarben [{a, b, ratio}] (scene.clean_mixes)
    base_filament: str | int | None = None  # whole model in filament n or mix "m1" …, only with edit
    device: bool = False  # slice on the user's device (app, engine/device.py)
    process_profile: int | None = None  # own process profile (userprofiles) instead of the quality
    filament_profiles: list[int | None] = Field(default_factory=list, max_length=32)  # per filament, None = matching
    # Orca's own profiles picked by name (GET /printers/{id}/system-profiles); own profiles above win
    process_name: str | None = Field(default=None, max_length=300)
    filament_names: list[str | None] = Field(default_factory=list, max_length=32)
    then: ThenIn | None = None  # start a job right after slicing (Print in one step)
    # different colours on one slot: swap the spool during the print (engine/swaps.py); off (the default for the
    # queue and API clients) = print them all with the spool in the slot
    swap: bool = False


def public_slice(r: dict) -> dict:
    return {
        "id": r["id"],
        "file_id": r["file_id"],
        "printer_id": r["printer_id"],
        "model": r["model"],
        "params": json.loads(r["params"] or "{}"),
        "status": r["status"],
        "result": json.loads(r["result"] or "{}"),
        "error": r["error"],
        "created_at": r["created_at"],
        "finished_at": r["finished_at"],
    }


def _decode_png(data: str | None) -> bytes | None:
    if not data:
        return None
    if "," in data:
        data = data.split(",", 1)[1]
    try:
        png = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return None
    return png if png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) < 2_000_000 else None


def filament_colors(tools: list[dict], mapping: list[int], wanted: list[dict], swap: bool = False) -> list[str]:
    """Colour per model filament: that of the spool in the mapped tool/slot, otherwise the one from the file.
    swap: several different colours on one slot are swapped during the print (engine/swaps.py): only the one
    closest to the loaded spool takes its colour, the others keep their own (preview, flush volumes)."""
    by_index = {t["index"]: t for t in tools}
    keep: set[int] = set()
    if swap:
        for tool in {m for m in mapping[: len(wanted)] if m is not None and m >= 0}:
            fils = [i for i, m in enumerate(mapping[: len(wanted)]) if m == tool]
            spool = (by_index.get(tool) or {}).get("color")
            own = [wanted[i].get("color") for i in fils]
            if len(fils) < 2 or not spool or all(color_distance(own[0], c) <= SIMILAR for c in own):
                continue
            closest = min(fils, key=lambda i: color_distance(spool, wanted[i].get("color")))
            keep.update(i for i in fils if i != closest and wanted[i].get("color"))
    out = []
    for i, w in enumerate(wanted):
        t = by_index.get(mapping[i]) if i < len(mapping) else None
        c = w.get("color") if i in keep else ((t or {}).get("color") or w.get("color"))
        out.append((c or "")[:7])
    return out


@router.get("/advanced")
def advanced_fields(
    printer_id: int,
    quality: str = "standard",
    plate_type: str | None = None,
    tool: int = 0,
    supports: str = "off",
    adhesion: str = "auto",
    strength: str = "normal",
    finish: str | None = None,
    process_profile: int | None = None,
    filament_profile: int | None = None,
    process_name: str | None = None,
    filament_name: str | None = None,
    user: dict = Depends(current_user),
    conn: sqlite3.Connection = Depends(get_db),
):
    """Advanced fields with the values that apply without changes (process profile with the basic settings
    + filament in the tool)."""
    prow = load_row(conn, printer_id)
    if not prow:
        raise HTTPException(404, {"code": "printer_not_found"})
    m = catalog.model(prow["model"])
    if quality not in m["quality"]:
        quality = "standard"
    plate_type = plate_type if plate_type in m["plates"] else (prow["settings"].get("plate") or m["default_plate"])
    lib = slicer.library()
    a = manager.adapters.get(printer_id)
    tools = a.state.get("tools", []) if a else []
    try:
        if process_profile:
            process = userprofiles.resolve(conn, process_profile, "process", prow["model"])[0]
        elif process_name and process_name in {p["name"] for p in catalog.system_processes(lib, m)}:
            process = lib.flat("process", process_name, m["vendor"])
        else:
            process = lib.flat("process", m["quality"][quality], m["vendor"])
        basic = catalog.clean_basic(
            {"supports": supports, "adhesion": adhesion, "strength": strength, "finish": finish}
        )
        process.update(catalog.basic_overrides(basic, plate_type))
        if filament_profile:
            filament, info = userprofiles.resolve(conn, filament_profile, "filament", prow["model"])
            name = info["name"]
        elif filament_name and filament_name in {x["name"] for x in catalog.system_filaments(lib, m)}:
            name = filament_name
            filament = lib.flat("filament", name)
        elif own := ((next((t for t in tools if t["index"] == tool), None) or {}).get("profile") or {}).get("id"):
            filament, info = userprofiles.resolve(conn, own, "filament", prow["model"])
            name = info["name"]
        else:
            name = filament_profiles(prow["model"], tools, [tool], [{}])[0]
            filament = lib.flat("filament", name)
    except HTTPException:
        raise
    except PROFILE_ERRORS as e:  # profiles missing (e.g. engine not installed)
        raise HTTPException(503, {"code": "profile_missing", "detail": str(e)}) from None
    return {
        "fields": catalog.ADVANCED,
        "defaults": catalog.advanced_defaults(process, filament, plate_type),
        "filament": name,
    }


@router.post("/slices")
async def create_slice(body: SliceIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return await start_slice(conn, user, body)


@router.post("/slices/adaptive")
async def adaptive_preview(
    body: SliceIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Adaptive layer height as slicing would write it (same request as POST /slices, nothing stored, no Orca):
    {"objects": {"<src>": {"height", "profile": [z0, h0, z1, h1, …]}}, "limits", "shared", "skipped"}."""
    a = manager.adapters.get(body.printer_id)
    state = dict(a.state) if a else None
    tools = list(state.get("tools") or []) if state else []
    return await asyncio.to_thread(_adaptive_preview, conn, user, body, tools, state)


def _adaptive_preview(conn, user: dict, body: SliceIn, tools: list[dict], state: dict | None) -> dict:
    body = body.model_copy(update={"thumbnail": None, "then": None, "extra_edits": [], "extra_plates": []})
    p = _plan_slice(conn, user, body, tools)
    if not any(spec.get("adaptive") for spec in (p.s.parts or {}).values()):
        return {"objects": {}}
    config.SLICES_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="adaptive-", dir=config.SLICES_DIR) as tmp:
        try:
            return slicer.adaptive_preview(_make_job(p, Path(tmp), tools, state))
        except slicer.SliceError as e:
            raise HTTPException(400, {"code": e.code, "detail": e.detail[:300]}) from None


@dataclasses.dataclass
class _PreparedSlice:
    sid: int
    job: slicer.SliceJob
    extras: list[tuple[int, int]]
    more_jobs: list[tuple[int, slicer.SliceJob]]
    group: list[dict]
    replaced: list[int]  # older slices of the file marked cancelled: stop their tasks
    printer_id: int
    printer_settings: dict | None  # changed settings of the printer (build plate) for the manager


async def start_slice(conn, user: dict, body: SliceIn, order_id: int | None = None) -> dict:
    """Check the request, store the slice (and its further plates) and start slicing in the background.
    order_id: slice for an order of the queue across printers (orders.py): it replaces no other slice of the
    file, and a slice the user starts on the print page doesn't replace it either.

    The checks read the 3MF (zip/XML) and write to SQLite: that runs in a worker thread, so a large file or slow
    storage doesn't hold up the event loop (printer status, camera, other requests)."""
    a = manager.adapters.get(body.printer_id)
    state = dict(a.state) if a else None
    tools = list(state.get("tools") or []) if state else []
    p = await asyncio.to_thread(_prepare_slice, conn, user, body, order_id, tools, state)
    if p.printer_settings is not None:
        manager.update_settings(p.printer_id, p.printer_settings)
    for o in p.replaced:
        t = _slice_tasks.pop(o, None)
        if t:
            t.cancel()
    out = public_slice(row(conn.execute("SELECT * FROM slices WHERE id = ?", (p.sid,))))
    # a request for the same file that was checked at the same time may have replaced this one meanwhile
    if out["status"] != "cancelled":
        _slice_tasks[p.sid] = asyncio.create_task(_run_slice(p.sid, p.job, p.extras, p.more_jobs, body.device))
    out["group"] = p.group
    return out


# Stages of preparing a slice (start_slice → _prepare_slice). The pure ones take plain values and have tests
# (tests/test_slice_stages.py); _prepare_slice reads the file, the profiles and the database around them.

# the request fields a calibration plate overrides: its slot, its settings, nothing else
_CALIBRATION_RESET = {
    "edit": None,
    "extra_edits": [],
    "paint": None,
    "parts": None,
    "mixes": [],
    "base_filament": None,
    "extra_plates": [],
    "use_creator": False,
    "filament_profiles": [],
    "filament_names": [],
}


def calibration_request(body: SliceIn, tool: int) -> SliceIn:
    """Stage 1, a calibration plate (calibration.py): the request reduced to the test's slot."""
    return body.model_copy(update={"mapping": [tool], **_CALIBRATION_RESET})


@dataclasses.dataclass
class SceneEdits:
    edit: list[dict] | None
    extra_edits: list[list[dict]]
    paint: dict | None
    parts: dict | None


def clean_scene(body: SliceIn, ext: str, n_src: int) -> SceneEdits:
    """Stage 2: edit, copies, painting and parts of the request, checked. n_src: objects in the source (3MF with
    an edit, else 1). Raises scene.EditError."""
    edit = scene.clean_edit(body.edit, n_src)
    extra_edits = [scene.clean_edit(e, n_src) for e in body.extra_edits] if edit else []
    paint = scene.clean_paint(body.paint)
    parts = scene.clean_parts(body.parts, n_src) if body.parts else None
    if parts and not edit:
        raise scene.EditError("parts_invalid")
    # STL/OBJ are only written as 3MF with edit (key "mesh"); 3MF projects name their meshes
    if paint and (("mesh" in paint) != (ext != ".3mf") or (ext != ".3mf" and not edit)):
        raise scene.EditError("paint_invalid")
    return SceneEdits(edit, extra_edits, paint, parts)


@dataclasses.dataclass
class FilamentPlan:
    wanted: list[dict]  # per filament of the model: what the file says ({"type", "color"}, maybe empty)
    mix_defs: str  # mixed colours as Orca's mixed_filament_definitions ("" = none)
    base_ext: int | None  # whole model in this filament (also a mix)


def plan_filaments(file_filaments: list[dict], s: SceneEdits, mixes: list[dict], base_filament) -> FilamentPlan:
    """Stage 3a: the model's filaments: the file's, plus painted colours and parts beyond them; mixed colours
    count after the real filaments (filament len(wanted) + k). Raises scene.EditError."""
    wanted = list(file_filaments or [{}])
    while len(wanted) < max(scene.paint_colors(s.paint), scene.parts_extruders(s.parts)):
        wanted.append({})
    mix_defs = scene.clean_mixes(mixes, len(wanted))
    n_mix = len(mixes) if mix_defs else 0
    scene.resolve_mixes(s.parts, len(wanted), n_mix)
    base_ext = None
    if base_filament not in (None, "", 1, "1"):
        v = str(base_filament)
        if re.fullmatch(r"m[1-8]", v) and int(v[1:]) <= n_mix:
            base_ext = len(wanted) + int(v[1:])
        elif v.isdigit() and 1 <= int(v) <= len(wanted):
            base_ext = int(v)
        else:
            raise scene.EditError("mix_unknown")
        if not s.edit:
            raise scene.EditError("edit_invalid")
    return FilamentPlan(wanted, mix_defs, base_ext)


def fill_mapping(mapping: list[int], n: int) -> list[int]:
    """Stage 3b: one slot per filament; missing ones take the last slot (or slot 0)."""
    out = list(mapping[:n])
    while len(out) < n:
        out.append(out[-1] if out else 0)
    return out


def pick_system_profiles(
    process_name: str | None,
    filament_names: list[str | None],
    filaments: list[str],
    processes: Callable[[], set[str]],
    allowed_filaments: Callable[[], set[str]],
) -> tuple[str | None, list[str], dict]:
    """Stage 3c: Orca profiles the user picked by name, only ones that fit the printer (the sets come from the
    callables, read only when needed). → (process name, filament profiles, what was picked for the params).
    Raises ValueError("profile_unknown")."""
    filaments = list(filaments)
    info: dict = {}
    chosen = None
    if process_name:
        if process_name not in processes():
            raise ValueError("profile_unknown")
        chosen = info["process"] = process_name
    if any(filament_names):
        allowed = allowed_filaments()
        for i, name in enumerate(filament_names[: len(filaments)]):
            if name:
                if name not in allowed:
                    raise ValueError("profile_unknown")
                filaments[i] = name
                info.setdefault("filaments", {})[str(i)] = name
    return chosen, filaments, info


def own_filament_ids(
    profile_ids: list[int | None], filament_names: list[str | None], tools: list[dict], mapping: list[int], n: int
) -> list[int | None]:
    """Stage 3d: own filament profile per filament: the one in the request, else (without an Orca profile picked by
    name) the one set for the mapped slot."""
    by_index = {t["index"]: t for t in tools}
    out = []
    for i in range(n):
        pid = profile_ids[i] if i < len(profile_ids) else None
        if not pid and not (i < len(filament_names) and filament_names[i]):
            pid = ((by_index.get(mapping[i]) or {}).get("profile") or {}).get("id")
        out.append(pid or None)
    return out


def slice_params(
    body: SliceIn,
    *,
    use_creator: bool,
    basic: dict,
    advanced: dict,
    plate_type: str,
    mapping: list[int],
    filaments: list[str],
    own_info: dict,
    sys_info: dict,
    s: SceneEdits,
    fp: FilamentPlan,
    calibration_id: int | None,
    order_id: int | None,
) -> dict:
    """Stage 4a: what is stored with the slice (slices.params)."""
    params = {
        "plate": body.plate,
        "use_creator": use_creator,
        "basic": basic,
        "plate_type": plate_type,
        "mapping": mapping,
        "filaments": filaments,
    }
    if own_info:
        params["profiles"] = own_info
    if sys_info:
        params["system_profiles"] = sys_info
    if body.device:
        params["device"] = True
    if advanced:
        params["advanced"] = advanced
    if s.edit:
        params["edit"] = s.edit
    if s.paint:
        params["painted"] = scene.paint_layers(s.paint)
    if fp.mix_defs:
        params["mixes"] = body.mixes
    if fp.base_ext:
        params["base_filament"] = str(body.base_filament)
    if calibration_id:
        params["calibration"] = calibration_id
    if order_id:
        params["order"] = order_id
    if body.swap:
        params["swap"] = True
    if s.parts:
        params["parts"] = {
            str(k): {"parts": [{"kind": p["kind"], "name": p["name"]} for p in v["parts"]], "ranges": len(v["ranges"])}
            for k, v in s.parts.items()
        }
    return params


def slice_group(sid: int, plate: int, extras: list[tuple[int, int]], copies: list[tuple[int, int]]) -> list[dict]:
    """Stage 5a: the slices the web app shows together: the copies (one per plate), else the plate and the further
    plates of the same run."""
    if len(copies) > 1:
        return [{"id": i, "plate": p} for i, p in copies]
    return [{"id": sid, "plate": plate}] + [{"id": i, "plate": p} for i, p in extras]


def then_params(then: ThenIn, group: list[dict]) -> dict:
    """Stage 5b: the start that follows slicing (run_then), waiting until the whole group is sliced."""
    return {
        "action": then.action,
        "options": jobs._clean_options(then.options),
        "plate_confirmed": then.plate_confirmed,
        "group": [g["id"] for g in group],
        "state": "waiting",
    }


def _store_slices(
    conn, f: dict, user: dict, prow: dict, model_id: str, params: dict, body: SliceIn, edit, extra_edits, analysis
) -> tuple[list[int], int, list[tuple[int, int]], list[tuple[int, list]], list[tuple[int, int]]]:
    """Stage 4b (database): replace older running slices of the file, store this one, its further plates and
    copies. → (replaced, sid, extras [(sid, plate)], more [(sid, edit)], copies [(sid, plate)])."""
    order_id = params.get("order")
    with transaction(conn):
        # replace older, still running jobs of the same file
        old = (
            []
            if order_id
            else [
                r["id"]
                for r in conn.execute(
                    "SELECT id FROM slices WHERE file_id = ? AND user_id = ? AND status IN ('queued', 'slicing', 'device') "
                    "AND json_extract(params, '$.order') IS NULL",
                    (f["id"], user["id"]),
                )
            ]
        )
        for sid in old:
            conn.execute("UPDATE slices SET status = 'cancelled', finished_at = ? WHERE id = ?", (_now(), sid))
        cur = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, params) VALUES (?,?,?,?,?)",
            (f["id"], user["id"], prow["id"], model_id, json.dumps(params)),
        )
        sid = cur.lastrowid
        if params.get("calibration"):
            calibration.slice_started(conn, params["calibration"], sid)
        # further plates: entries of their own, sliced in the same Orca run
        extras: list[tuple[int, int]] = []
        if f["ext"] == ".3mf" and not edit:
            known = {p.get("index") for p in analysis.get("plates") or []}
            for p in dict.fromkeys(body.extra_plates):
                if p != body.plate and p in known:
                    c2 = conn.execute(
                        "INSERT INTO slices(file_id, user_id, printer_id, model, params) VALUES (?,?,?,?,?)",
                        (f["id"], user["id"], prow["id"], model_id, json.dumps({**params, "plate": p, "group": sid})),
                    )
                    extras.append((c2.lastrowid, p))
        # many copies: further plates with their own edit, one Orca run per distinct arrangement
        more: list[tuple[int, list]] = []
        copies: list[tuple[int, int]] = [(sid, 1)]
        seen = {json.dumps(edit): sid}
        for k, e in enumerate(extra_edits, start=2):
            key = json.dumps(e)
            if key not in seen:
                c3 = conn.execute(
                    "INSERT INTO slices(file_id, user_id, printer_id, model, params) VALUES (?,?,?,?,?)",
                    (f["id"], user["id"], prow["id"], model_id, json.dumps({**params, "edit": e, "group": sid})),
                )
                seen[key] = c3.lastrowid
                more.append((c3.lastrowid, e))
            copies.append((seen[key], k))
    return old, sid, extras, more, copies


@dataclasses.dataclass
class _Plan:
    """What a slice request comes to before anything is stored: file, printer, scene, filaments, profiles."""

    body: SliceIn
    f: dict
    prow: dict
    test: dict | None
    model_id: str
    analysis: dict
    use_creator: bool
    plate_type: str
    basic: dict
    advanced: dict
    s: SceneEdits
    fp: FilamentPlan
    mapping: list[int]
    filaments: list[str]
    process_name: str | None
    sys_info: dict
    own_process: dict | None
    own_fils: list
    own_info: dict
    fallbacks: list[dict]  # catalog.filament_choice: materials without a profile of their own


def _plan_slice(conn, user: dict, body: SliceIn, tools: list[dict]) -> _Plan:
    """Steps 1 to 3 of _prepare_slice: check the request, read the file and the profiles. Stores nothing."""
    # 1. the request: file, printer, calibration plate
    f = _get_file(conn, body.file_id, user)
    prow = load_row(conn, body.printer_id)
    if not prow:
        raise HTTPException(404, {"code": "printer_not_found"})
    test = None
    if f.get("kind") == "calibration":
        test = calibration.for_slice(conn, f, prow["id"])
        body = calibration_request(body, test["tool"])
    model_id = prow["model"]
    m = catalog.model(model_id)
    analysis = json.loads(f["analysis"] or "{}")
    use_creator = body.use_creator and f["ext"] == ".3mf" and analysis.get("creator_settings")
    plate_type = body.plate_type or prow["settings"].get("plate") or m["default_plate"]
    if plate_type not in m["plates"]:
        raise HTTPException(400, {"code": "plate_unknown"})
    basic = catalog.clean_basic(body.basic)
    advanced = catalog.clean_advanced(body.advanced)
    # 2. scene: edit, copies, painting, parts
    try:
        n_src = len(scene.project_items(model_path(f))) if f["ext"] == ".3mf" and body.edit else 1
        s = clean_scene(body, f["ext"], n_src)
    except scene.EditError as e:
        raise HTTPException(400, {"code": str(e)}) from None
    except (KeyError, zipfile.BadZipFile):
        raise HTTPException(400, {"code": "file_broken"}) from None
    # 3. filaments and profiles
    try:
        fp = plan_filaments(analysis.get("filaments"), s, body.mixes, body.base_filament)
    except scene.EditError as e:
        raise HTTPException(400, {"code": str(e)}) from None
    mapping = fill_mapping(body.mapping, len(fp.wanted))
    try:
        filaments, fallbacks = filament_choice(model_id, tools, mapping, fp.wanted)
    except KeyError as e:
        raise HTTPException(400, {"code": "profile_missing", "detail": str(e)}) from None
    try:
        process_name, filaments, sys_info = pick_system_profiles(
            body.process_name if not body.process_profile else None,
            body.filament_names,
            filaments,
            lambda: {p["name"] for p in catalog.system_processes(slicer.library(), m)},
            lambda: {x["name"] for x in catalog.system_filaments(slicer.library(), m)},
        )
    except ValueError as e:
        raise HTTPException(400, {"code": str(e)}) from None
    own_process, own_fils, own_info = None, [], {}
    if body.process_profile:
        own_process, info = userprofiles.resolve(conn, body.process_profile, "process", model_id)
        own_info["process"] = info
    for i, pid in enumerate(
        own_filament_ids(body.filament_profiles, body.filament_names, tools, mapping, len(fp.wanted))
    ):
        if pid:
            flat, info = userprofiles.resolve(conn, pid, "filament", model_id)
            own_fils.append(flat)
            own_info.setdefault("filaments", {})[str(i)] = info
        else:
            own_fils.append(None)
    fallbacks = used_fallbacks(fallbacks, body.filament_names, own_fils)
    return _Plan(
        body,
        f,
        prow,
        test,
        model_id,
        analysis,
        bool(use_creator),
        plate_type,
        basic,
        advanced,
        s,
        fp,
        mapping,
        filaments,
        process_name,
        sys_info,
        own_process,
        own_fils,
        own_info,
        fallbacks,
    )


def used_fallbacks(fallbacks: list[dict], filament_names: list[str | None], own_fils: list) -> list[dict]:
    """The profile fallbacks (catalog.filament_choice) the slice can use: not where the user picked an Orca or an
    own profile. With a 3MF's own settings the slicer keeps only the swapped ones (slicer._creator_swaps)."""
    return [
        fb
        for fb in fallbacks
        if not (fb["filament"] < len(filament_names) and filament_names[fb["filament"]])
        and not (fb["filament"] < len(own_fils) and own_fils[fb["filament"]])
    ]


def _make_job(p: _Plan, workdir: Path, tools: list[dict], state: dict | None) -> slicer.SliceJob:
    """Step 5 of _prepare_slice: the slicer job for a plan."""
    return slicer.SliceJob(
        source=model_path(p.f),
        source_name=p.f["name"],
        model_id=p.model_id,
        workdir=workdir,
        plate=1 if p.s.edit else p.body.plate,  # edited projects only have one plate left
        basic=p.basic,
        advanced=p.advanced,
        plate_type=p.plate_type,
        filaments=p.filaments,
        use_creator=p.use_creator,
        creator_foreign=p.use_creator and not catalog.same_printer(p.model_id, p.analysis.get("creator_printer")),
        thumbnail=_decode_png(p.body.thumbnail),
        edit=p.s.edit,
        paint=p.s.paint,
        parts=p.s.parts,
        mixes=p.fp.mix_defs,
        base_extruder=p.fp.base_ext,
        colors=filament_colors(tools, p.mapping, p.fp.wanted, swap=p.body.swap),
        process_profile=p.own_process,
        filament_data=p.own_fils,
        process_name=p.process_name,
        nozzle_type=nozzle.effective_type(p.prow["settings"], state),
        calib=p.test["calib"] if p.test else None,
        adaptive_mesh=p.prow["settings"].get("adaptive_mesh", True) is not False,
        shared_check=shared_check(p.body, p.prow["id"], p.mapping, p.fp.wanted),
        profile_fallbacks=p.fallbacks,
    )


def shared_check(body: SliceIn, printer_id: int, mapping: list[int], wanted: list[dict]) -> dict | None:
    """What the slicer needs for the warning "shared_slot" (engine/swaps.py shared_slots): the mapping and the
    model's own colours (not the spools'), None when the spools are swapped during the print."""
    if swaps_on(body, printer_id):
        return None
    return {"mapping": list(mapping), "colors": [w.get("color") for w in wanted]}


def swaps_on(body: SliceIn, printer_id: int) -> bool:
    """Spool swaps during the print: asked for and the printer offers them (jobs.swap_plan)."""
    a = manager.adapters.get(printer_id)
    return bool(body.swap and a and a.capabilities().get("filament_swap"))


def _prepare_slice(
    conn, user: dict, body: SliceIn, order_id: int | None, tools: list[dict], state: dict | None
) -> _PreparedSlice:
    """The synchronous part of start_slice (worker thread): check, store, build the slicer job.
    tools/state: snapshot of the printer's live state, taken in the event loop."""
    p = _plan_slice(conn, user, body, tools)
    body, f, prow, s, fp = p.body, p.f, p.prow, p.s, p.fp
    # 4. store: params, the printer's build plate, the slice rows
    params = slice_params(
        body,
        use_creator=p.use_creator,
        basic=p.basic,
        advanced=p.advanced,
        plate_type=p.plate_type,
        mapping=p.mapping,
        filaments=p.filaments,
        own_info=p.own_info,
        sys_info=p.sys_info,
        s=s,
        fp=fp,
        calibration_id=p.test["id"] if p.test else None,
        order_id=order_id,
    )
    printer_settings = None  # remember the build plate per printer
    if prow["settings"].get("plate") != p.plate_type:
        prow["settings"]["plate"] = p.plate_type
        conn.execute("UPDATE printers SET settings = ? WHERE id = ?", (json.dumps(prow["settings"]), prow["id"]))
        printer_settings = prow["settings"]
    old, sid, extras, more, copies = _store_slices(
        conn, f, user, prow, p.model_id, params, body, s.edit, s.extra_edits, p.analysis
    )
    # 5. the slicer job(s), the group, the start that follows
    job = _make_job(p, config.SLICES_DIR / str(sid), tools, state)
    more_jobs = [(i, dataclasses.replace(job, workdir=config.SLICES_DIR / str(i), edit=e)) for i, e in more]
    group = slice_group(sid, body.plate, extras, copies)
    if body.then:
        params["then"] = then_params(body.then, group)
        conn.execute("UPDATE slices SET params = ? WHERE id = ?", (json.dumps(params), sid))
    return _PreparedSlice(sid, job, extras, more_jobs, group, old, prow["id"], printer_settings)


async def _set_slice(sid: int, **values) -> dict | None:
    conn = db.connect()
    try:
        cols = ", ".join(f"{k} = ?" for k in values)
        conn.execute(f"UPDATE slices SET {cols} WHERE id = ? AND status != 'cancelled'", (*values.values(), sid))
        r = row(conn.execute("SELECT * FROM slices WHERE id = ?", (sid,)))
    finally:
        conn.close()
    if r:
        await hub.broadcast({"type": "slice", "slice": public_slice(r)})
    return r


async def _run_slice(
    sid: int,
    job: slicer.SliceJob,
    extras: list[tuple[int, int]] | None = None,
    more: list[tuple[int, slicer.SliceJob]] | None = None,
    on_device: bool = False,
) -> None:
    """extras: further plates from the same run; more: further plates with their own edit (own run).
    on_device: Orca runs on the user's device (engine/device.py), the server prepares and evaluates.
    Each result gets `duration`: seconds from the start of this job to the finished result (waiting for a free
    slicer and, on the device, fetching and sending back included). Further plates taken from the same run without
    slicing again get `cached` instead."""
    t0 = time.monotonic()
    took = lambda: round(time.monotonic() - t0, 1)  # noqa: E731
    extras = extras or []
    runner = device.runner(_set_slice) if on_device else None
    more = more or []
    others = [e for e, _ in extras] + [m for m, _ in more]
    try:

        async def on_state(s):
            for i in [sid, *(e for e, _ in extras)]:
                await _set_slice(i, status=s)

        res = await slicer.run(job, on_state, runner)
        if job.calib:  # calibration test: its commands per layer into the G-code
            await asyncio.to_thread(calibration.postprocess, job, res)
        res["duration"] = took()
        await _set_slice(sid, status="done", result=json.dumps(res), finished_at=_now())
        for eid, plate in extras:
            try:
                r2 = await asyncio.to_thread(slicer.collect_other, job, plate, config.SLICES_DIR / str(eid))
                r2["cached"] = True
                await _set_slice(eid, status="done", result=json.dumps(r2), finished_at=_now())
            except slicer.SliceError as e:
                await _set_slice(
                    eid,
                    status="failed",
                    error=json.dumps({"code": e.code, "detail": e.detail[:500]}),
                    finished_at=_now(),
                )
        for mid, mjob in more:
            try:

                async def on_more(s, mid=mid):
                    await _set_slice(mid, status=s)

                r3 = await slicer.run(mjob, on_more, runner)
                r3["duration"] = took()
                await _set_slice(mid, status="done", result=json.dumps(r3), finished_at=_now())
            except slicer.SliceError as e:
                log.warning("Slice %s: %s %s", mid, e.code, e.detail)
                await _set_slice(
                    mid,
                    status="failed",
                    error=json.dumps({"code": e.code, "detail": e.detail[:500]}),
                    finished_at=_now(),
                )
        try:
            await run_then(sid)
        except Exception:  # noqa: BLE001 – the slice is done; a failed follow-up start must not mark it failed
            log.exception("Slice %s: start after slicing", sid)
    except asyncio.CancelledError:
        shutil.rmtree(job.workdir, ignore_errors=True)
        for _, mjob in more:
            shutil.rmtree(mjob.workdir, ignore_errors=True)
        raise
    except slicer.SliceError as e:
        log.warning("Slice %s: %s %s", sid, e.code, e.detail)
        for i in [sid, *others]:
            await _set_slice(
                i, status="failed", error=json.dumps({"code": e.code, "detail": e.detail[:500]}), finished_at=_now()
            )
    except Exception as e:  # noqa: BLE001 – task boundary: any other error marks the slice failed
        log.exception("Slice %s", sid)
        for i in [sid, *others]:
            await _set_slice(
                i,
                status="failed",
                error=json.dumps({"code": "slice_failed", "detail": str(e)[:500]}),
                finished_at=_now(),
            )
    finally:
        _slice_tasks.pop(sid, None)


@router.get("/slices/{sid}")
def get_slice(sid: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return public_slice(_get_slice(conn, sid, user))


@router.post("/slices/{sid}/cancel")
async def cancel_slice(sid: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Stop slicing (with its further plates) and drop a start that was asked for afterwards."""
    s = _get_slice(conn, sid, user)
    params = json.loads(s["params"] or "{}")
    if (params.get("then") or {}).get("state") == "waiting":
        params["then"]["state"] = "cancelled"
        await _set_slice(sid, params=json.dumps(params))
    if s["status"] in ("queued", "slicing", "device"):
        ids = [sid] + [
            r["id"]
            for r in rows(conn.execute("SELECT id FROM slices WHERE json_extract(params, '$.group') = ?", (sid,)))
        ]
        for i in ids:
            await _set_slice(i, status="cancelled", finished_at=_now())
        t = _slice_tasks.pop(sid, None)
        if t:
            t.cancel()
    return public_slice(row(conn.execute("SELECT * FROM slices WHERE id = ?", (sid,))))


@router.get("/slices/{sid}/thumbnail.png")
def slice_thumbnail(sid: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _get_slice(conn, sid, user)
    p = config.SLICES_DIR / str(sid) / "thumb.png"
    if not p.exists():
        raise HTTPException(404, {"code": "no_thumbnail"})
    return FileResponse(p, media_type="image/png")


def _gcode_from_3mf(res3mf: Path, plate: int, dest: Path) -> bool:
    """Get the plate's G-code from the result. Orca also stores it separately, but not when it was sliced
    on the device (engine/device.py only sends the result back)."""
    try:
        with zipfile.ZipFile(res3mf) as z:
            name = f"Metadata/plate_{plate}.gcode"
            if name not in z.namelist():
                return False
            tmp = dest.with_suffix(".tmp")
            with z.open(name) as src, open(tmp, "wb") as out:
                shutil.copyfileobj(src, out)
            tmp.replace(dest)
            return True
    except (OSError, zipfile.BadZipFile):
        return False


@router.get("/slices/{sid}/layers.bin")
async def slice_layers(
    sid: int, request: Request, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Layer preview (format see engine/layers.py), gzip, cached in the slice folder."""
    r = _get_slice(conn, sid, user)
    if r["status"] != "done":
        raise HTTPException(409, {"code": "slice_not_ready"})
    result = json.loads(r["result"] or "{}")
    w = config.SLICES_DIR / str(sid)
    plate = int(result.get("plate") or 1)
    gcode = w / f"plate_{plate}.gcode"
    if not gcode.exists() and not await asyncio.to_thread(_gcode_from_3mf, w / "result.gcode.3mf", plate, gcode):
        raise HTTPException(404, {"code": "no_layers"})
    headers = {"Cache-Control": "private, max-age=3600"}
    if "gzip" in request.headers.get("accept-encoding", ""):
        gz = await asyncio.to_thread(_layers_gz, gcode, w)
        headers["Content-Encoding"] = "gzip"
        return FileResponse(gz, media_type="application/octet-stream", headers=headers)
    data = await asyncio.to_thread(layers.cached, gcode, w / "layers.bin")
    return Response(data, media_type="application/octet-stream", headers=headers)


def _layers_gz(gcode: Path, w: Path) -> Path:
    """layers.bin packed once and kept next to it (older slices get it on the first request), so a request
    only reads a file instead of packing several MB again."""
    gz = w / "layers.bin.gz"
    try:
        if gz.stat().st_mtime >= gcode.stat().st_mtime:
            with gzip.open(gz, "rb") as f:
                if f.read(4) == layers.MAGIC:  # older format: pack again
                    return gz
    except (OSError, EOFError):
        pass
    data = layers.cached(gcode, w / "layers.bin")
    # own temporary name per call: two requests at once must not write into the same file
    tmp = w / f"layers.bin.gz.{os.getpid()}.{threading.get_ident()}.tmp"
    tmp.write_bytes(gzip.compress(data, 5))
    tmp.replace(gz)
    return gz


async def run_then(sid: int) -> None:
    """Print in one step: after slicing start (or queue/upload) what the user asked for.
    Further plates go into the queue one after another. Anything in the way → held, with a reason."""
    conn = db.connect()
    try:
        s = row(conn.execute("SELECT * FROM slices WHERE id = ?", (sid,)))
        params = json.loads(s["params"] or "{}") if s else {}
        then = params.get("then")
        if not then or then.get("state") != "waiting" or s["status"] != "done":
            return
        group = [row(conn.execute("SELECT * FROM slices WHERE id = ?", (i,))) for i in then.get("group") or [sid]]
        state, reason, job_ids = "started", None, []
        reason_data: dict = {}
        if any(not g or g["status"] != "done" for g in group):
            state, reason = "held", "slice_failed"
        else:
            reason = jobs._hold_reason(s)
            if reason:
                state = "held"
        if state == "started":
            try:
                j = await jobs._new_job(
                    conn,
                    group[0],
                    s["user_id"],
                    then["action"],
                    then.get("options") or {},
                    bool(then.get("plate_confirmed")),
                )
                job_ids.append(j["id"])
                rest = "upload" if then["action"] == "upload" else "queue"
                for g in group[1:]:
                    job_ids.append(
                        (await jobs._new_job(conn, g, s["user_id"], rest, then.get("options") or {}, False))["id"]
                    )
            except HTTPException as e:
                state = "held"
                reason = (e.detail or {}).get("code", "send_failed") if isinstance(e.detail, dict) else "send_failed"
                if isinstance(e.detail, dict):  # e.g. the tools of tool_no_filament, for the message
                    reason_data = {k: v for k, v in e.detail.items() if k not in ("code", "detail")}
        params["then"] = {**then, "state": state, "reason": reason, "reason_data": reason_data, "jobs": job_ids}
        file_id = s["file_id"]
        user_id = s["user_id"]
    finally:
        conn.close()
    await _set_slice(sid, params=json.dumps(params))
    if state == "held":
        await push.notify(
            "problem",
            "Druck nicht gestartet",
            "Das Slicen ist fertig, der Druck wartet auf dich.",
            f"#/print/{file_id}",
            f"slice-{sid}",
            user_id=user_id,
        )
