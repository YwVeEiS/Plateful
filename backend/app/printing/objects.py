"""Skipping objects of a running print (and choosing them for a job before it starts)."""

from __future__ import annotations

import json
import sqlite3
import zipfile

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import config
from ..auth import current_user
from ..db import get_db, row, rows, transaction
from ..engine import catalog, objects
from ..printers.base import BUSY, PrinterError
from ..printers.manager import load_row, manager
from . import jobs
from .common import log

router = APIRouter(prefix="/api", tags=["printing"])


def _slice_objects(s: dict | None) -> list[dict]:
    if not s:
        return []
    result = json.loads(s["result"] or "{}")
    try:
        return objects.for_slice(config.SLICES_DIR / str(s["id"]), result.get("output") or "")
    except (OSError, zipfile.BadZipFile, ValueError):
        log.exception("Objects of slice %s", s["id"])
        return []


def _bed(model_id: str) -> list[float] | None:
    return catalog.capabilities(model_id)["bed_size"]


def _running_job(conn, printer_id: int, state: dict) -> dict | None:
    """Our job the printer is running (also one already marked as ended)."""
    for j in rows(
        conn.execute(
            "SELECT * FROM jobs WHERE printer_id = ? AND remote_file IS NOT NULL "
            "ORDER BY status = 'printing' DESC, id DESC LIMIT 20",
            (printer_id,),
        )
    ):
        if jobs._matches(j, state):
            return j
    return None


def _printer_objects(conn, printer_id: int) -> dict:
    a = manager.adapters.get(printer_id)
    prow = load_row(conn, printer_id)
    if not a or not prow:
        raise HTTPException(404, {"code": "printer_not_found"})
    st = a.state
    busy = st.get("status") in BUSY
    job = _running_job(conn, printer_id, st) if busy else None
    own = _slice_objects(row(conn.execute("SELECT * FROM slices WHERE id = ?", (job["slice_id"],))) if job else None)
    live = a.printer_objects() if busy else []
    if live:
        names = {o["id"].upper(): o["name"] for o in own}
        objs = [
            {
                "id": o["id"],
                "name": names.get(o["id"].upper()) or objects.pretty(o["id"]),
                "polygon": [[round(float(x), 1), round(float(y), 1)] for x, y in o["polygon"]],
            }
            for o in live
        ]
    else:
        objs = own if busy else []
    return {
        "objects": objs,
        "skipped": list(st.get("skipped_objects") or []),
        "current": st.get("current_object"),
        "bed": _bed(prow["model"]),
        "job_id": job["id"] if job else None,
    }


@router.get("/printers/{printer_id}/objects")
def printer_objects(printer_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Objects of the running print: outline, which are skipped, which is printing."""
    return _printer_objects(conn, printer_id)


class SkipIn(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=200)


def _check_skip(ids: list[str], objs: list[dict], skipped: list[str]) -> list[str]:
    known = {o["id"].upper() for o in objs}
    new = [i for i in dict.fromkeys(ids) if i.upper() not in {x.upper() for x in skipped}]
    if any(i.upper() not in known for i in new):
        raise HTTPException(400, {"code": "object_unknown"})
    if known and known <= {x.upper() for x in [*skipped, *new]}:
        raise HTTPException(409, {"code": "skip_all"})  # that's cancelling the print
    return new


@router.post("/printers/{printer_id}/objects/skip")
async def skip_printer_objects(
    printer_id: int, body: SkipIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Skip objects of the running print. Can't be undone."""
    data = _printer_objects(conn, printer_id)
    if manager.adapters[printer_id].state.get("status") not in BUSY:
        raise HTTPException(409, {"code": "printer_not_printing"})
    new = _check_skip(body.ids, data["objects"], data["skipped"])
    if new:
        try:
            await manager.adapters[printer_id].skip_objects(new)
        except PrinterError as e:
            raise HTTPException(409, {"code": e.code, "detail": e.detail}) from None
    if data["job_id"]:
        j = row(conn.execute("SELECT options FROM jobs WHERE id = ?", (data["job_id"],)))
        opts = json.loads(j["options"] or "{}")
        opts["skip"] = list(dict.fromkeys([*(opts.get("skip") or []), *new]))
        with transaction(conn):
            jobs._set_job(conn, data["job_id"], options=json.dumps(opts))
        await jobs._broadcast_job(data["job_id"])
    return {"ok": True, "skipped": new}


def _job_with_objects(conn, job_id: int) -> tuple[dict, list[dict]]:
    j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
    if not j:
        raise HTTPException(404, {"code": "job_not_found"})
    return j, _slice_objects(row(conn.execute("SELECT * FROM slices WHERE id = ?", (j["slice_id"],))))


@router.get("/jobs/{job_id}/objects")
def job_objects(job_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Objects of a job's plate and the ones chosen to skip at the start."""
    j, objs = _job_with_objects(conn, job_id)
    prow = load_row(conn, j["printer_id"])
    return {
        "objects": objs,
        "skipped": json.loads(j["options"] or "{}").get("skip") or [],
        "bed": _bed(prow["model"]) if prow else None,
    }


@router.put("/jobs/{job_id}/skip")
async def set_job_skip(
    job_id: int, body: SkipIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Choose objects to skip before the job starts; sent to the printer once it runs it."""
    j, objs = _job_with_objects(conn, job_id)
    if j["status"] not in ("queued", "uploaded", "failed"):
        raise HTTPException(409, {"code": "job_running"})
    _check_skip(body.ids, objs, [])
    opts = json.loads(j["options"] or "{}")
    opts["skip"] = list(dict.fromkeys(body.ids))
    if not opts["skip"]:
        opts.pop("skip")
    with transaction(conn):
        jobs._set_job(conn, job_id, options=json.dumps(opts))
    await jobs._broadcast_job(job_id)
    return jobs.public_job(row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))))
