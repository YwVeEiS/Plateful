"""Print jobs: create, send to the printer, start after "Plate is clear", list, cancel; objects chosen before the
start are applied once the printer runs the job."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import config, db
from ..auth import current_user
from ..db import get_db, row, rows, transaction
from ..engine import files3d, swaps
from ..live import hub
from ..printers.base import BUSY, PrinterError
from ..printers.manager import load_row, manager
from ..printers.types import PrinterState
from ..store import own_slice as _get_slice
from .common import _now, log

router = APIRouter(prefix="/api", tags=["printing"])

_job_tasks: dict[int, asyncio.Task] = {}


class JobIn(BaseModel):
    slice_id: int
    action: Literal["print", "queue", "upload"] = "print"
    plate_confirmed: bool = False
    options: dict = Field(default_factory=dict)


ACTIVE = ("queued", "sending", "printing", "uploaded")


def public_job(r: dict) -> dict:
    return {
        "id": r["id"],
        "slice_id": r["slice_id"],
        "printer_id": r["printer_id"],
        "user_id": r["user_id"],
        "name": r["name"],
        "status": r["status"],
        "mapping": json.loads(r["mapping"] or "[]"),
        "options": json.loads(r["options"] or "{}"),
        "remote_file": r["remote_file"],
        "error": json.loads(r["error"]) if r["error"] else None,
        "position": r["position"],
        "created_at": r["created_at"],
        "started_at": r["started_at"],
        "finished_at": r["finished_at"],
    }


def _job_mapping(slice_row: dict) -> list[int]:
    params = json.loads(slice_row["params"] or "{}")
    result = json.loads(slice_row["result"] or "{}")
    used = set(result.get("used_filaments") or range(len(params.get("mapping") or [0])))
    return [t if i in used else -1 for i, t in enumerate(params.get("mapping") or [0])]


def _clean_options(o: dict) -> dict:
    out = {k: bool(o[k]) for k in ("bed_level", "flow_cali", "timelapse", "first_layer") if k in o}
    if isinstance(o.get("skip"), list) and o["skip"]:
        out["skip"] = [str(x) for x in o["skip"]][:200]  # objects to skip (engine/objects.py ids)
    return out


def swap_plan(s: dict, mapping: list[int]) -> dict | None:
    """Spool swaps during the print for this slice and mapping (engine/swaps.py), None when the printer doesn't
    offer them or the slice was made without "swap" (the queue, API clients)."""
    params = json.loads(s["params"] or "{}")
    a = manager.adapters.get(s["printer_id"])
    if params.get("swap") is not True or not a:
        return None
    mode = a.capabilities().get("filament_swap")
    if not mode:
        return None
    result = json.loads(s["result"] or "{}")
    return swaps.plan(result, mapping, list(a.state.get("tools") or []), live=mode == "live")


@router.get("/slices/{slice_id}/swaps")
def slice_swaps(slice_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """The swap plan of a finished slice with its mapping, and a mapping without conflicts if one exists:
    {"plan": {...} | None, "suggestion": [tool per filament] | None}."""
    s = _get_slice(conn, slice_id, user)
    if s["status"] != "done":
        raise HTTPException(409, {"code": "slice_not_ready"})
    mapping = _job_mapping(s)
    p = swap_plan(s, mapping)
    suggestion = None
    if p and p["conflicts"]:
        a = manager.adapters.get(s["printer_id"])
        tools = list(a.state.get("tools") or []) if a else []
        live = bool(a) and a.capabilities().get("filament_swap") == "live"
        suggestion = swaps.suggest(json.loads(s["result"] or "{}"), mapping, tools, live)
    return {"plan": p, "suggestion": suggestion}


def _check_swaps(plan: dict | None, starting: bool) -> None:
    """Colours that overlap on one slot can't be printed; at the start each slot with a swap must hold its first
    colour (after a swap it holds the last one: print again, further plates)."""
    if not plan:
        return
    if plan["conflicts"]:
        raise HTTPException(409, {"code": "swap_conflict", "conflicts": plan["conflicts"]})
    wrong = [x for x in plan["start"] if not x["ok"]]
    if starting and wrong:
        raise HTTPException(409, {"code": "swap_start", "slots": wrong})


async def _broadcast_job(job_id: int) -> None:
    conn = db.connect()
    try:
        r = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
    finally:
        conn.close()
    if r:
        await hub.broadcast({"type": "job", "job": public_job(r)})


def _set_job(conn, job_id: int, **values) -> None:
    cols = ", ".join(f"{k} = ?" for k in values)
    conn.execute(f"UPDATE jobs SET {cols} WHERE id = ?", (*values.values(), job_id))


async def _mark_plate_clear(printer_id: int) -> None:
    a = manager.adapters.get(printer_id)
    if not a:
        return
    conn = db.connect()
    try:
        prow = load_row(conn, printer_id)
        prow["settings"]["cleared"] = a.state.get("job_file")
        conn.execute("UPDATE printers SET settings = ? WHERE id = ?", (json.dumps(prow["settings"]), printer_id))
    finally:
        conn.close()
    manager.update_settings(printer_id, prow["settings"])


def _ensure_can_start(printer_id: int, mapping: list[int], plate_confirmed: bool) -> None:
    a = manager.adapters.get(printer_id)
    if not a:
        raise HTTPException(404, {"code": "printer_not_found"})
    pub = manager.public(printer_id)
    if not plate_confirmed and not pub["plate_clear"]:
        raise HTTPException(409, {"code": "plate_not_clear"})
    try:
        a.check_ready([m for m in mapping if m >= 0])
        a.check_mapping(mapping)
    except PrinterError as e:
        raise HTTPException(409, {"code": e.code, "detail": e.detail, **e.extra}) from None


@router.post("/jobs")
async def create_job(body: JobIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    s = _get_slice(conn, body.slice_id, user)
    return await _new_job(conn, s, user["id"], body.action, body.options, body.plate_confirmed)


async def _new_job(
    conn, s: dict, user_id: int, action: str, options: dict, plate_confirmed: bool, mapping: list[int] | None = None
) -> dict:
    """Job for a finished slice: print now, queue or only upload. HTTPException if it can't start."""
    if s["status"] != "done":
        raise HTTPException(409, {"code": "slice_not_ready"})
    printer_id = s["printer_id"]
    if not printer_id or printer_id not in manager.adapters:
        raise HTTPException(404, {"code": "printer_not_found"})
    f = row(conn.execute("SELECT name FROM files WHERE id = ?", (s["file_id"],)))
    mapping = mapping if mapping is not None else _job_mapping(s)
    options = _clean_options(options)
    plan = swap_plan(s, mapping)
    _check_swaps(plan, starting=action == "print")
    if plan and plan["swaps"]:
        options["swaps"] = [{**sw, "state": "pending"} for sw in plan["swaps"]]
    if action == "print":
        _ensure_can_start(printer_id, mapping, plate_confirmed)
        if plate_confirmed:
            await _mark_plate_clear(printer_id)
    status = {"print": "sending", "queue": "queued", "upload": "sending"}[action]
    with transaction(conn):
        pos = conn.execute(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM jobs WHERE printer_id = ?", (printer_id,)
        ).fetchone()[0]
        cur = conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, mapping, options, position) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                s["id"],
                printer_id,
                user_id,
                Path(f["name"]).stem if f else "Druck",
                status,
                json.dumps(mapping),
                json.dumps(options),
                pos,
            ),
        )
        jid = cur.lastrowid
    if action in ("print", "upload"):
        _job_tasks[jid] = asyncio.create_task(_send(jid, start=action == "print"))
    await _broadcast_job(jid)
    out = public_job(row(conn.execute("SELECT * FROM jobs WHERE id = ?", (jid,))))
    warnings = _start_warnings(s)
    if warnings:
        out["warnings"] = warnings
    return out


def _start_warnings(s: dict) -> list[dict]:
    """Slice warnings an API client should hear about when it starts the job (no start is refused for them):
    several colours on one slot without spool swaps print all in the spool's colour."""
    result = json.loads(s["result"] or "{}")
    return [w for w in result.get("warnings") or [] if w.get("code") == "shared_slot"]


def _hold_reason(s: dict) -> str | None:
    """Reasons not to start on its own after slicing: the user should look first."""
    result = json.loads(s["result"] or "{}")
    if any(w.get("code") == "nozzle_too_soft" for w in result.get("warnings") or []):
        return "nozzle_too_soft"
    return None


async def _send(job_id: int, start: bool) -> None:
    conn = db.connect()
    try:
        j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
        s = row(conn.execute("SELECT * FROM slices WHERE id = ?", (j["slice_id"],)))
        result = json.loads(s["result"] or "{}")
        path = config.SLICES_DIR / str(s["id"]) / result.get("output", "")
        out_ext = ".gcode.3mf" if path.name.endswith(".gcode.3mf") else ".gcode"
        remote_name = f"{files3d.safe_stem(j['name'], 40)}_{job_id}{out_ext}"
        a = manager.adapters.get(j["printer_id"])
        if not a:
            raise PrinterError("printer_not_found")
        if not path.exists():
            raise PrinterError("slice_missing")
        planned = json.loads(j["options"] or "{}").get("swaps")
        if planned:  # the job's own copy with the pauses for the spool swaps
            copy = path.parent / f"job_{job_id}{out_ext}"
            try:
                await asyncio.to_thread(swaps.write_job_copy, path, copy, planned)
            except (OSError, ValueError, KeyError) as e:
                raise PrinterError("swap_failed", str(e)) from None
            path = copy
        try:
            remote = await a.send_job(path, remote_name, json.loads(j["mapping"]), start, json.loads(j["options"]))
        finally:
            if planned:
                path.unlink(missing_ok=True)
        _set_job(
            conn,
            job_id,
            status="printing" if start else "uploaded",
            remote_file=remote,
            started_at=_now() if start else None,
            error=None,
        )
        if start and json.loads(j["options"] or "{}").get("skip"):
            asyncio.create_task(_apply_skip(job_id))
    except asyncio.CancelledError:
        raise
    except PrinterError as e:
        _set_job(
            conn,
            job_id,
            status="failed",
            error=json.dumps({"code": e.code, "detail": e.detail[:300]}),
            finished_at=_now(),
        )
    except Exception as e:  # noqa: BLE001 – task boundary: any other error marks the job failed
        log.exception("Job %s", job_id)
        _set_job(
            conn,
            job_id,
            status="failed",
            error=json.dumps({"code": "send_failed", "detail": str(e)[:300]}),
            finished_at=_now(),
        )
    finally:
        conn.close()
        _job_tasks.pop(job_id, None)
    await _broadcast_job(job_id)


@router.get("/jobs")
def list_jobs(
    printer_id: int | None = None, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    q = (
        "SELECT * FROM jobs WHERE (status IN ('queued','sending','printing','uploaded') "
        "OR id IN (SELECT id FROM jobs ORDER BY id DESC LIMIT 20))"
    )
    args: list = []
    if printer_id:
        q += " AND printer_id = ?"
        args.append(printer_id)
    q += " ORDER BY CASE status WHEN 'printing' THEN 0 WHEN 'sending' THEN 1 WHEN 'queued' THEN 2 ELSE 3 END, position, id DESC"
    return {"jobs": [public_job(r) for r in rows(conn.execute(q, args))]}


class StartIn(BaseModel):
    plate_confirmed: bool = False


@router.post("/jobs/{job_id}/start")
async def start_job(
    job_id: int, body: StartIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
    if not j:
        raise HTTPException(404, {"code": "job_not_found"})
    if j["status"] not in ("queued", "uploaded", "failed"):
        raise HTTPException(409, {"code": "job_not_startable"})
    mapping = json.loads(j["mapping"])
    _ensure_can_start(j["printer_id"], mapping, body.plate_confirmed)
    s = row(conn.execute("SELECT * FROM slices WHERE id = ?", (j["slice_id"],)))
    if s and json.loads(j["options"] or "{}").get("swaps"):
        _check_swaps(swap_plan(s, mapping), starting=True)
    if body.plate_confirmed:
        await _mark_plate_clear(j["printer_id"])
    opts = json.loads(j["options"] or "{}")
    if opts.get("swaps"):  # a new attempt: the swaps start over
        opts["swaps"] = [{**sw, "state": "pending"} for sw in opts["swaps"]]
    _set_job(conn, job_id, status="sending", error=None, finished_at=None, options=json.dumps(opts))
    _job_tasks[job_id] = asyncio.create_task(_send(job_id, start=True))
    await _broadcast_job(job_id)
    out = public_job(row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))))
    warnings = _start_warnings(s) if s else []
    if warnings:
        out["warnings"] = warnings
    return out


async def _apply_skip(job_id: int) -> None:
    """Objects chosen before the start: send them once the printer runs the job (Klipper only after the
    G-code defined its objects). Checked and sent again: while preparing a printer may not take it."""
    sent, last = 0, 0.0
    loop = asyncio.get_running_loop()
    for _ in range(600):  # ~20 min
        await asyncio.sleep(2)
        conn = db.connect()
        try:
            j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
        finally:
            conn.close()
        ids = json.loads(j["options"] or "{}").get("skip") or [] if j else []
        a = manager.adapters.get(j["printer_id"]) if j else None
        if not ids or not a or j["status"] != "printing":
            return
        st = a.state
        if st.get("status") not in BUSY or not _matches(j, st):
            continue
        if a.capabilities()["skip_objects"] == "defined" and not a.printer_objects():
            continue
        done = {x.upper() for x in st.get("skipped_objects") or []}
        missing = [i for i in ids if i.upper() not in done]
        if not missing:
            return
        if sent >= 5:
            log.warning("Job %s: printer doesn't skip %s", job_id, missing)
            return
        if sent and loop.time() - last < 20:
            continue
        try:
            await a.skip_objects(missing)
        except PrinterError as e:
            log.warning("Job %s: skip %s: %s", job_id, missing, e)
            if e.code in ("object_unknown", "not_supported"):
                return
        sent, last = sent + 1, loop.time()


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Take a waiting job out of the queue. Running prints are cancelled at the printer."""
    j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
    if not j:
        raise HTTPException(404, {"code": "job_not_found"})
    if j["status"] not in ("queued", "uploaded", "failed"):
        raise HTTPException(409, {"code": "job_running"})
    _set_job(conn, job_id, status="cancelled", finished_at=_now())
    await _broadcast_job(job_id)
    return {"ok": True}


def _matches(job: dict, state: PrinterState) -> bool:
    remote = job.get("remote_file") or ""
    stem = Path(remote).name.removesuffix(".gcode.3mf").removesuffix(".gcode")
    hay = f"{state.get('job_file') or ''} {state.get('job_name') or ''}"
    return bool(stem) and stem in hay
