"""Queue across printers (feature 8): "print this wherever red PLA is loaded".

An order holds the printer independent part of a slice request (`spec`), the wished filaments (`wants`: material
and colour per filament), how exact the colour must be (`color_mode`) and optionally the printers it may go to.
dispatch.py hands it to the next free fitting printer, slices it there and then asks "Plate clear? Start"
(or starts on its own on printers with "Use the next free plate").

Status: waiting → slicing → ready → sending → printing → done; failed / cancelled. While slicing or ready the
printer is reserved for the order; "Another printer" (release) frees it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import db
from .auth import current_user, iso, now_utc
from .db import get_db, row, rows, transaction
from .engine import scene
from .live import hub

log = logging.getLogger("plateful.orders")
router = APIRouter(prefix="/api/orders", tags=["orders"])

STATUSES = ("waiting", "slicing", "ready", "sending", "printing", "done", "failed", "cancelled")
OPEN = ("waiting", "slicing", "ready", "sending", "printing")
RESERVING = ("slicing", "ready", "sending")  # the printer belongs to the order
ENDED_SHOWN_HOURS = 24  # finished orders stay in the list this long
MAX_PLATES = 50


def _now() -> str:
    return iso(now_utc())


# --- Output --------------------------------------------------------------------------------------


def public_order(r: dict, detail: bool = True) -> dict:
    spec = json.loads(r["spec"] or "{}")
    out = {
        "id": r["id"],
        "user_id": r["user_id"],
        "file_id": r["file_id"],
        "name": r["name"],
        "status": r["status"],
        "printer_id": r["printer_id"],
        "slice_id": r["slice_id"],
        "job_id": r["job_id"],
        "position": r["position"],
        "reason": r["reason"],
        "color_mode": r["color_mode"],
        "wants": json.loads(r["wants"] or "[]"),
        "allowed": json.loads(r["allowed"] or "[]"),
        "skipped": json.loads(r["skipped"] or "[]"),
        "plate": spec.get("plate", 1),
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }
    if detail and r["status"] == "waiting":
        from . import dispatch

        out.update(dispatch.fitting(r))
    return out


def load(conn, order_id: int) -> dict | None:
    return row(conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)))


async def announce(order_id: int) -> None:
    conn = db.connect()
    try:
        r = load(conn, order_id)
    finally:
        conn.close()
    if r:
        await hub.broadcast({"type": "order", "order": public_order(r)})


def set_order(conn, order_id: int, **values) -> None:
    values["updated_at"] = _now()
    cols = ", ".join(f"{k} = ?" for k in values)
    conn.execute(f"UPDATE orders SET {cols} WHERE id = ?", (*values.values(), order_id))


def _visible(r: dict | None) -> dict:
    if not r:
        raise HTTPException(404, {"code": "order_not_found"})
    return r


def _own(r: dict | None, user: dict) -> dict:
    r = _visible(r)
    if r["user_id"] != user["id"] and user["role"] != "admin":
        raise HTTPException(403, {"code": "order_foreign"})
    return r


# --- Input ---------------------------------------------------------------------------------------


class WantIn(BaseModel):
    type: str | None = Field(default=None, max_length=20)
    color: str | None = Field(default=None, pattern=r"^#?[0-9A-Fa-f]{6}$")


class OrderIn(BaseModel):
    file_id: int
    plate: int = Field(default=1, ge=1, le=200)
    plates: list[int] = Field(default_factory=list, max_length=MAX_PLATES)  # further plates: one order each
    use_creator: bool = False
    basic: dict = Field(default_factory=dict)
    advanced: dict = Field(default_factory=dict)
    process_profile: int | None = None
    filament_profiles: list[int | None] = Field(default_factory=list, max_length=32)
    thumbnail: str | None = None
    edit: list[dict] | None = None
    extra_edits: list[list[dict]] = Field(default_factory=list, max_length=MAX_PLATES)  # copies: one order each
    paint: list[dict] | None = None
    parts: dict | None = None
    mixes: list[dict] = Field(default_factory=list, max_length=8)
    base_filament: str | int | None = None
    options: dict = Field(default_factory=dict)
    # arrangement on the bed of the preview: [min x, min y, max x, max y, height] in mm and that bed's size
    bounds: list[float] | None = Field(default=None, min_length=5, max_length=5)
    bed: list[float] | None = Field(default=None, min_length=2, max_length=2)
    wants: list[WantIn] = Field(default_factory=list, max_length=32)
    color_mode: str = Field(default="similar", pattern="^(similar|any|exact)$")
    allowed: list[int] = Field(default_factory=list, max_length=50)
    wish_id: int | None = None  # family mode: the approved wish follows this order


def _clean_wants(wants: list[WantIn]) -> list[dict]:
    out = []
    for w in wants:
        t = (w.type or "").strip().upper()[:20] or None
        c = ("#" + w.color.lstrip("#").upper()) if w.color else None
        out.append({"type": t, "color": c})
    return out or [{"type": None, "color": None}]


def _check_scene(conn, body: OrderIn, f: dict) -> None:
    """Catch broken edits now instead of when a printer is free."""
    from .printing import model_path

    try:
        n_src = len(scene.project_items(model_path(f))) if f["ext"] == ".3mf" and body.edit else 1
        if body.edit is not None:
            scene.clean_edit(body.edit, n_src)
            for e in body.extra_edits:
                scene.clean_edit(e, n_src)
        scene.clean_paint(body.paint)
        if body.parts:
            if not body.edit:
                raise scene.EditError("parts_invalid")
            scene.clean_parts(body.parts, n_src)
    except scene.EditError as e:
        raise HTTPException(400, {"code": str(e)}) from None
    except (KeyError, OSError, zipfile.BadZipFile):
        raise HTTPException(400, {"code": "file_broken"}) from None


# --- Routes --------------------------------------------------------------------------------------


@router.post("", status_code=201)
async def create_order(body: OrderIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Queue a print for the next free fitting printer. Several plates or copies: one order per plate."""
    from .printing import _clean_options, _get_file

    f = _get_file(conn, body.file_id, user)
    if f.get("kind") == "calibration":
        raise HTTPException(400, {"code": "order_calibration"})  # a calibration plate belongs to its printer
    await asyncio.to_thread(_check_scene, conn, body, f)  # reads the 3MF: not in the event loop
    known = {r[0] for r in conn.execute("SELECT id FROM printers")}
    allowed = [p for p in dict.fromkeys(body.allowed) if p in known]
    if body.allowed and not allowed:
        raise HTTPException(400, {"code": "printer_not_found"})
    base = body.model_dump(exclude={"plates", "extra_edits", "wants", "color_mode", "allowed", "wish_id", "options"})
    base["options"] = _clean_options(body.options)
    specs = [base]
    if body.edit and body.extra_edits:
        # copies on further plates: same settings, the plate's own arrangement (centred like the first one)
        specs += [{**base, "edit": e, "bounds": None} for e in body.extra_edits]
    elif not body.edit and f["ext"] == ".3mf":
        plates = {p.get("index") for p in json.loads(f["analysis"] or "{}").get("plates") or []}
        specs += [
            {**base, "plate": p, "bounds": None, "thumbnail": None}
            for p in dict.fromkeys(body.plates)
            if p != body.plate and p in plates
        ]
    wants = _clean_wants(body.wants)
    stem = Path(f["name"]).stem or "Druck"
    ids = []
    with transaction(conn):
        pos = conn.execute("SELECT COALESCE(MAX(position), 0) FROM orders").fetchone()[0]
        for k, spec in enumerate(specs):
            name = stem if len(specs) == 1 else f"{stem} ({k + 1}/{len(specs)})"
            cur = conn.execute(
                "INSERT INTO orders(user_id, file_id, name, spec, wants, color_mode, allowed, position) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    user["id"],
                    f["id"],
                    name,
                    json.dumps(spec),
                    json.dumps(wants),
                    body.color_mode,
                    json.dumps(allowed),
                    pos + k + 1,
                ),
            )
            ids.append(cur.lastrowid)
    if body.wish_id:
        await _link_wish(conn, body.wish_id, ids[0], user)
    for i in ids:
        await announce(i)
    from . import dispatch

    dispatch.kick()
    return {"orders": [public_order(load(conn, i)) for i in ids]}


async def _link_wish(conn, wish_id: int, order_id: int, user: dict) -> None:
    from . import wishes

    try:
        await wishes.approve(wish_id, wishes.ApproveIn(order_id=order_id), user, conn)
    except HTTPException as e:  # the order runs anyway; the admin can see the wish on its page
        log.info("Wish %s not linked: %s", wish_id, e.detail)


@router.get("")
def list_orders(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Open orders in their order, then the ones that ended in the last day."""
    items = rows(
        conn.execute(
            "SELECT * FROM orders WHERE status IN ('waiting','slicing','ready','sending','printing') "
            "OR updated_at > datetime('now', ?) "
            "ORDER BY CASE WHEN status IN ('done','failed','cancelled') THEN 1 ELSE 0 END, position, id",
            (f"-{ENDED_SHOWN_HOURS} hours",),
        )
    )
    return {"orders": [public_order(r) for r in items]}


@router.get("/summary")
def summary(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """For the printers page: how many orders wait and how many are ready to start."""
    waiting = conn.execute("SELECT COUNT(*) FROM orders WHERE status IN ('waiting','slicing')").fetchone()[0]
    ready = conn.execute("SELECT COUNT(*) FROM orders WHERE status = 'ready'").fetchone()[0]
    return {"waiting": waiting, "ready": ready}


@router.get("/{order_id}")
def get_order(order_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return public_order(_visible(load(conn, order_id)))


class OrderPatch(BaseModel):
    position: int | None = Field(default=None, ge=1)  # 1 = first of the open orders
    color_mode: str | None = Field(default=None, pattern="^(similar|any|exact)$")
    allowed: list[int] | None = Field(default=None, max_length=50)  # also forgets "Another printer"


@router.patch("/{order_id}")
async def patch_order(
    order_id: int, body: OrderPatch, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    r = _own(load(conn, order_id), user)
    if r["status"] not in OPEN:
        raise HTTPException(409, {"code": "order_ended"})
    moved = []
    with transaction(conn):
        if body.color_mode is not None or body.allowed is not None:
            if r["status"] != "waiting":
                raise HTTPException(409, {"code": "order_assigned"})
            vals = {}
            if body.color_mode is not None:
                vals["color_mode"] = body.color_mode
            if body.allowed is not None:
                known = {x[0] for x in conn.execute("SELECT id FROM printers")}
                vals["allowed"] = json.dumps([p for p in dict.fromkeys(body.allowed) if p in known])
                vals["skipped"] = "[]"
            set_order(conn, order_id, **vals)
        if body.position is not None:
            ids = [
                x[0]
                for x in conn.execute(
                    "SELECT id FROM orders WHERE status IN ('waiting','slicing','ready','sending','printing') "
                    "ORDER BY position, id"
                )
            ]
            ids.remove(order_id)
            ids.insert(min(body.position, len(ids) + 1) - 1, order_id)
            for k, i in enumerate(ids, start=1):
                conn.execute("UPDATE orders SET position = ? WHERE id = ? AND position != ?", (k, i, k))
            moved = ids
    for i in moved or [order_id]:
        await announce(i)
    from . import dispatch

    dispatch.kick()
    return public_order(load(conn, order_id))


async def _stop_slice(conn, r: dict) -> None:
    """Stop slicing the order's slice (if it still runs)."""
    from . import printing

    sid = r["slice_id"]
    if sid and r["status"] == "slicing":
        t = printing._slice_tasks.pop(sid, None)
        if t:
            t.cancel()
        conn.execute(
            "UPDATE slices SET status = 'cancelled', finished_at = ? WHERE id = ? "
            "AND status IN ('queued', 'slicing', 'device')",
            (_now(), sid),
        )


@router.delete("/{order_id}")
async def delete_order(order_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Take an order out of the queue (a running print is cancelled at the printer, not here)."""
    r = _own(load(conn, order_id), user)
    if r["status"] in ("sending", "printing"):
        raise HTTPException(409, {"code": "order_running"})
    if r["status"] in OPEN:
        await _stop_slice(conn, r)
        set_order(conn, order_id, status="cancelled")
        await announce(order_id)
        from . import dispatch

        dispatch.kick()
    return {"ok": True}


class StartIn(BaseModel):
    plate_confirmed: bool = False


@router.post("/{order_id}/start")
async def start_order(
    order_id: int,
    body: StartIn | None = None,
    user: dict = Depends(current_user),
    conn: sqlite3.Connection = Depends(get_db),
):
    """ "Plate clear? Start": print the sliced order on its printer. 409 plate_not_clear → ask first."""
    body = body or StartIn()
    r = _own(load(conn, order_id), user)
    if r["status"] != "ready":
        raise HTTPException(409, {"code": "order_not_ready"})
    from . import dispatch

    await dispatch.start(conn, r, body.plate_confirmed)
    return public_order(load(conn, order_id))


@router.post("/{order_id}/release")
async def release_order(order_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """ "Another printer": give the reserved printer back, the order waits for the next one (not this one).
    A failed order waits again, too (print it again)."""
    r = _own(load(conn, order_id), user)
    if r["status"] not in ("slicing", "ready", "failed"):
        raise HTTPException(409, {"code": "order_not_assigned"})
    skipped = json.loads(r["skipped"] or "[]")
    if r["status"] in ("slicing", "ready") and r["printer_id"] and r["printer_id"] not in skipped:
        skipped.append(r["printer_id"])
    await _stop_slice(conn, r)
    set_order(
        conn,
        order_id,
        status="waiting",
        printer_id=None,
        slice_id=None,
        job_id=None,
        reason=None,
        skipped=json.dumps(skipped),
    )
    await announce(order_id)
    from . import dispatch

    dispatch.kick()
    return public_order(load(conn, order_id))
