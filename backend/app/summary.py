"""Lean printer list for the Android home screen widget: name, status, progress, remaining time, preview."""

from __future__ import annotations

import re
import sqlite3

from fastapi import APIRouter, Depends

from . import config
from .auth import current_user
from .db import get_db, row
from .printers.manager import manager

router = APIRouter(prefix="/api", tags=["printers"])

BUSY = ("preparing", "printing", "paused")
# a preview only makes sense while the print is on the plate
WITH_THUMB = (*BUSY, "finished")


def pretty_name(name: str | None) -> str | None:
    """File name of the print as a title, like the printer card does it (no folder, no extension, no "_3")."""
    if not name:
        return None
    n = re.sub(r"^.*/", "", name)
    n = re.sub(r"\.(gcode\.3mf|gcode|3mf)$", "", n, flags=re.I)
    n = re.sub(r"_\d+$", "", n)
    return re.sub(r"_+", " ", n).strip() or None


def _thumb_slice(conn: sqlite3.Connection, printer_id: int) -> int | None:
    """Slice of the current or last print whose preview image exists (same rule as /thumbnail.png)."""
    j = row(
        conn.execute(
            "SELECT slice_id FROM jobs WHERE printer_id = ? AND status IN ('printing', 'done') "
            "ORDER BY COALESCE(started_at, created_at) DESC, id DESC LIMIT 1",
            (printer_id,),
        )
    )
    if not j or not (config.SLICES_DIR / str(j["slice_id"]) / "thumb.png").exists():
        return None
    return j["slice_id"]


def _num(v, digits: int | None = None):
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, digits) if digits is not None else int(round(f))


@router.get("/printers/summary")
def printers_summary(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Per printer only what the widget shows. thumb_url carries the slice, so the app loads each picture once."""
    out = []
    for p in manager.all_public():
        s = p.get("state") or {}
        status = s.get("status") or "offline"
        progress = _num(s.get("progress"), 3)
        if progress is not None:
            progress = min(max(progress, 0.0), 1.0)
        remaining = _num(s.get("remaining"))
        sid = _thumb_slice(conn, p["id"]) if status in WITH_THUMB else None
        out.append(
            {
                "id": p["id"],
                "name": p["name"],
                "status": status,
                "progress": progress,
                "remaining": remaining if remaining and remaining > 0 and status in BUSY else None,
                "job_name": pretty_name(s.get("job_name") or s.get("job_file")) if status in WITH_THUMB else None,
                "thumb_url": f"/api/printers/{p['id']}/thumbnail.png?v={sid}" if sid else None,
            }
        )
    return {"printers": out, "busy": sum(1 for p in out if p["status"] in BUSY)}
