"""Print again: the same slice result on the same printer, with another slot assignment where the printer can."""

from __future__ import annotations

import json
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import config
from ..auth import current_user
from ..db import get_db, row
from ..printers.manager import manager
from . import jobs

router = APIRouter(prefix="/api", tags=["printing"])


def _can_remap(printer_id: int) -> bool:
    """Can the printer take another filament → slot assignment at the start, without new G-code?
    Bambu: ams_mapping of the start command, U1: MAP_TABLE, QIDI Box: value_t variables (SAVE_VARIABLE).
    Other Klipper printers and Prusa can't."""
    a = manager.adapters.get(printer_id)
    return bool(a) and a.capabilities()["can_remap"]


def _repeat_info(conn, j: dict) -> dict:
    s = row(conn.execute("SELECT * FROM slices WHERE id = ?", (j["slice_id"],)))
    result = json.loads(s["result"] or "{}") if s else {}
    out = config.SLICES_DIR / str(s["id"]) / (result.get("output") or "") if s else None
    f = row(conn.execute("SELECT id FROM files WHERE id = ? AND deleted_at IS NULL", (s["file_id"],))) if s else None
    old = json.loads(j["mapping"] or "[]")
    types = result.get("filament_types") or []
    colours = result.get("filament_colours") or []
    fils = [
        {
            "index": i,
            "slot": m,
            "type": types[i] if i < len(types) else None,
            "color": colours[i] if i < len(colours) else None,
        }
        for i, m in enumerate(old)
        if m is not None and m >= 0
    ]
    return {
        "job_id": j["id"],
        "name": j["name"],
        "printer_id": j["printer_id"],
        "slice_id": j["slice_id"],
        "file_id": f["id"] if f else None,
        "filaments": fils,
        "options": json.loads(j["options"] or "{}"),
        "slice_ready": bool(s and s["status"] == "done" and out and out.is_file()),
        "can_remap": _can_remap(j["printer_id"]),
    }


def _repeat_job(conn, job_id: int, user: dict) -> dict:
    j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
    if not j or (j["user_id"] != user["id"] and user["role"] != "admin"):
        raise HTTPException(404, {"code": "job_not_found"})
    return j


@router.get("/jobs/{job_id}/repeat")
def repeat_info(job_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """What "Print again" needs: the filaments with their slot, whether the slice result is still there and
    whether the printer can take another assignment without slicing again."""
    return _repeat_info(conn, _repeat_job(conn, job_id, user))


class RepeatIn(BaseModel):
    slots: dict[int, int] = Field(default_factory=dict)  # filament index → tool/slot (only the changed ones)
    action: Literal["print", "queue"] = "print"
    plate_confirmed: bool = False


@router.post("/jobs/{job_id}/repeat")
async def repeat_job(
    job_id: int, body: RepeatIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Print the same G-code again, optionally with other slots for its filaments. 409 needs_slice if that
    takes new G-code: result deleted, printer can't reassign, or the slot holds another material."""
    j = _repeat_job(conn, job_id, user)
    info = _repeat_info(conn, j)
    if not info["slice_ready"]:
        raise HTTPException(409, {"code": "needs_slice", "reason": "slice_gone"})
    mapping = json.loads(j["mapping"] or "[]")
    used = {f["index"]: f for f in info["filaments"]}
    a = manager.adapters.get(j["printer_id"])
    tools = {t["index"]: t for t in (a.state.get("tools") or [])} if a else {}
    for i, slot in body.slots.items():
        if i not in used:
            raise HTTPException(400, {"code": "filament_unknown"})
        if slot == mapping[i]:
            continue
        if not info["can_remap"]:
            raise HTTPException(409, {"code": "needs_slice", "reason": "no_remap"})
        tool = tools.get(slot)
        if not tool or tool.get("empty"):
            raise HTTPException(400, {"code": "slot_unknown"})
        have, want = str(tool.get("type") or "").upper(), str(used[i]["type"] or "").upper()
        if have and want and have != want:
            raise HTTPException(409, {"code": "needs_slice", "reason": "material"})
        mapping[i] = slot
    s = row(conn.execute("SELECT * FROM slices WHERE id = ?", (j["slice_id"],)))
    opts = {k: v for k, v in info["options"].items() if k != "skip"}
    return await jobs._new_job(conn, s, user["id"], body.action, opts, body.plate_confirmed, mapping=mapping)
