"""Family mode: wish accounts (role requester) wish for prints, an admin approves or declines.

A wish names a model of the wisher's library, colours (from what is loaded right now, or "any"), copies and a note.
Approving links it to the job the admin creates on the print page (#/print/<file>?wish=<id>); from then on the
wish follows that job (queued, printing, done) through the live hub. Every change is a notification:
new wishes to the admins (push kind "wish"), decisions and progress to the wisher.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import db
from .auth import admin_user, current_user, iso, now_utc
from .db import get_db, row, rows, transaction
from .live import hub

log = logging.getLogger("plateful.wishes")
router = APIRouter(prefix="/api/wishes", tags=["wishes"])
catalog_router = APIRouter(prefix="/api/catalog", tags=["wishes"])

STATUSES = ("open", "approved", "declined", "queued", "printing", "done", "cancelled")
# job status → wish status (a job that failed or was cancelled sends the wish back to "approved":
# the admin can print it again and link the new job)
JOB_TO_WISH = {
    "queued": "queued",
    "uploaded": "queued",
    "sending": "printing",
    "printing": "printing",
    "done": "done",
    "failed": "approved",
    "cancelled": "approved",
}
# order of the queue across printers (feature 8) → wish status
ORDER_TO_WISH = {
    "waiting": "queued",
    "slicing": "queued",
    "ready": "queued",
    "sending": "printing",
    "printing": "printing",
    "done": "done",
    "failed": "approved",
    "cancelled": "approved",
}
LINKABLE = ("open", "approved", "queued", "printing")  # an admin may (re)link these to a job
MAX_COPIES = 20


# --- Colours that are loaded right now --------------------------------------------------------


def loaded_colors() -> list[dict]:
    """Colours loaded in all printers, merged: only colour and material, no printer names."""
    from .printers.manager import manager

    seen: dict[tuple[str, str], dict] = {}
    for pid in list(manager.rows):
        pub = manager.public(pid) or {}
        for t in (pub.get("state") or {}).get("tools") or []:
            color = str(t.get("color") or "").strip().lstrip("#").upper()[:6]
            if not color or t.get("empty") or t.get("loaded") is False:
                continue
            material = str(t.get("type") or "").strip()[:20]
            key = (color, material.upper())
            seen.setdefault(key, {"color": "#" + color, "material": material})
    return sorted(seen.values(), key=lambda c: (c["material"], c["color"]))


@catalog_router.get("/colors")
def catalog_colors(user: dict = Depends(current_user)):
    return {"colors": loaded_colors()}


# --- Output -----------------------------------------------------------------------------------

_SELECT = """SELECT w.*, u.username, u.display_name, f.deleted_at AS file_deleted, f.name AS file_name,
                    j.printer_id AS job_printer
             FROM wishes w LEFT JOIN users u ON u.id = w.user_id LEFT JOIN files f ON f.id = w.file_id
             LEFT JOIN jobs j ON j.id = w.job_id"""


def public_wish(r: dict, admin: bool = False) -> dict:
    out = {
        "id": r["id"],
        "user_id": r["user_id"],
        "file_id": r["file_id"] if not r.get("file_deleted") else None,
        "name": r["name"],
        "colors": json.loads(r["colors"] or "[]"),
        "copies": r["copies"],
        "note": r["note"],
        "status": r["status"],
        "decision_note": r["decision_note"],
        "created_at": r["created_at"],
        "decided_at": r["decided_at"],
        "updated_at": r["updated_at"],
        "from": r.get("display_name") or r.get("username") or "",
        "progress": None,
    }
    if r["status"] == "printing" and r.get("job_printer"):
        from .printers.manager import manager

        st = (manager.public(r["job_printer"]) or {}).get("state") or {}
        if st.get("status") in ("printing", "paused", "preparing"):
            out["progress"] = st.get("progress")
    if admin:
        out["job_id"] = r["job_id"]
        out["order_id"] = r["order_id"]
    return out


def _load(conn, wish_id: int) -> dict | None:
    return row(conn.execute(_SELECT + " WHERE w.id = ?", (wish_id,)))


def _visible(r: dict | None, user: dict) -> dict:
    if not r or (r["user_id"] != user["id"] and user["role"] != "admin"):
        raise HTTPException(404, {"code": "wish_not_found"})
    return r


async def _announce(wish_id: int) -> None:
    """Live event for the wisher and the admins (the hub filters: wish accounts only get their own)."""
    conn = db.connect()
    try:
        r = _load(conn, wish_id)
    finally:
        conn.close()
    if r:
        await hub.broadcast({"type": "wish", "wish": public_wish(r)})


def _admins(conn) -> list[int]:
    return [x[0] for x in conn.execute("SELECT id FROM users WHERE role = 'admin' AND disabled = 0")]


async def _notify(user_ids: list[int], title: str, body: str, wish_id: int) -> None:
    from .push import notify

    for uid in user_ids:
        try:
            await notify("wish", title, body, url="#/wishes", tag=f"wish-{wish_id}", user_id=uid)
        except Exception:  # noqa: BLE001 – a notification must not break the request
            log.exception("Notification for wish %s", wish_id)


STATUS_TEXT = {
    "approved": "wurde freigegeben.",
    "declined": "wurde abgelehnt.",
    "queued": "ist in der Warteschlange.",
    "printing": "wird gerade gedruckt.",
    "done": "ist fertig!",
    "cancelled": "wurde zurückgezogen.",
}


def _title(r: dict) -> str:
    return Path(r["name"]).stem or "Modell"


# --- Routes -------------------------------------------------------------------------------------


class ColorIn(BaseModel):
    color: str = Field(pattern=r"^#?[0-9A-Fa-f]{6}$")
    material: str = Field(default="", max_length=20)


class WishIn(BaseModel):
    file_id: int
    colors: list[ColorIn] = Field(default_factory=list, max_length=16)  # empty = colour doesn't matter
    copies: int = Field(default=1, ge=1, le=MAX_COPIES)
    note: str = Field(default="", max_length=500)


@router.post("", status_code=201)
async def create_wish(body: WishIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    f = row(conn.execute("SELECT * FROM files WHERE id = ? AND deleted_at IS NULL", (body.file_id,)))
    if not f or f["user_id"] != user["id"]:
        raise HTTPException(404, {"code": "file_not_found"})
    colors = [{"color": "#" + c.color.lstrip("#").upper(), "material": c.material.strip()} for c in body.colors]
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO wishes(user_id, file_id, name, colors, copies, note) VALUES (?,?,?,?,?,?)",
            (user["id"], f["id"], f["name"], json.dumps(colors), body.copies, body.note.strip()),
        )
        wid = cur.lastrowid
    r = _load(conn, wid)
    who = user.get("display_name") or user["username"]
    await _notify(
        [a for a in _admins(conn) if a != user["id"]],
        f"Neuer Druckwunsch von {who}",
        f"„{_title(r)}“"
        + (f" ×{body.copies}" if body.copies > 1 else "")
        + (f": {body.note.strip()[:120]}" if body.note.strip() else ""),
        wid,
    )
    await _announce(wid)
    return public_wish(r, user["role"] == "admin")


@router.get("")
def list_wishes(all: bool = True, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Own wishes; admins see everyone's (all=false: only their own)."""
    admin = user["role"] == "admin"
    if admin and all:
        items = rows(conn.execute(_SELECT + " ORDER BY w.status != 'open', w.id DESC LIMIT 300"))
    else:
        items = rows(conn.execute(_SELECT + " WHERE w.user_id = ? ORDER BY w.id DESC LIMIT 300", (user["id"],)))
    return {"wishes": [public_wish(r, admin) for r in items]}


@router.get("/summary")
def summary(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """For the navigation: admins see the open wishes (badge) and whether there are wish accounts at all."""
    if user["role"] == "admin":
        open_ = conn.execute("SELECT COUNT(*) FROM wishes WHERE status = 'open'").fetchone()[0]
        requesters = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'requester'").fetchone()[0]
        total = conn.execute("SELECT COUNT(*) FROM wishes").fetchone()[0]
        return {"open": open_, "requesters": requesters, "total": total}
    open_ = conn.execute(
        "SELECT COUNT(*) FROM wishes WHERE user_id = ? AND status IN ('open', 'approved', 'queued', 'printing')",
        (user["id"],),
    ).fetchone()[0]
    return {"open": open_, "requesters": 0, "total": open_}


@router.get("/{wish_id}")
def get_wish(wish_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return public_wish(_visible(_load(conn, wish_id), user), user["role"] == "admin")


class ApproveIn(BaseModel):
    job_id: int | None = None
    order_id: int | None = None  # queue across printers (feature 8): the wish follows that order
    note: str = Field(default="", max_length=300)


@router.post("/{wish_id}/approve")
async def approve(
    wish_id: int,
    body: ApproveIn | None = None,
    user: dict = Depends(admin_user),
    conn: sqlite3.Connection = Depends(get_db),
):
    """Approve; with job_id the wish follows that job from now on."""
    body = body or ApproveIn()
    r = _visible(_load(conn, wish_id), user)
    if r["status"] not in LINKABLE:
        raise HTTPException(409, {"code": "wish_closed"})
    status = "approved"
    if body.order_id is not None:
        o = row(conn.execute("SELECT status FROM orders WHERE id = ?", (body.order_id,)))
        if not o:
            raise HTTPException(404, {"code": "order_not_found"})
        status = ORDER_TO_WISH.get(o["status"], "approved")
    if body.job_id is not None:
        j = row(conn.execute("SELECT status FROM jobs WHERE id = ?", (body.job_id,)))
        if not j:
            raise HTTPException(404, {"code": "job_not_found"})
        status = JOB_TO_WISH.get(j["status"], "approved")
    with transaction(conn):
        conn.execute(
            "UPDATE wishes SET status = ?, job_id = COALESCE(?, job_id), order_id = COALESCE(?, order_id), "
            "decided_by = ?, decided_at = COALESCE(decided_at, ?), updated_at = ?, "
            "decision_note = CASE WHEN ? != '' THEN ? ELSE decision_note END WHERE id = ?",
            (
                status,
                body.job_id,
                body.order_id,
                user["id"],
                iso(now_utc()),
                iso(now_utc()),
                body.note.strip(),
                body.note.strip(),
                wish_id,
            ),
        )
    if status != r["status"]:
        await _notify([r["user_id"]], "Dein Druckwunsch", f"„{_title(r)}“ {STATUS_TEXT[status]}", wish_id)
    await _announce(wish_id)
    return public_wish(_load(conn, wish_id), True)


class DeclineIn(BaseModel):
    note: str = Field(default="", max_length=300)


@router.post("/{wish_id}/decline")
async def decline(
    wish_id: int,
    body: DeclineIn | None = None,
    user: dict = Depends(admin_user),
    conn: sqlite3.Connection = Depends(get_db),
):
    body = body or DeclineIn()
    r = _visible(_load(conn, wish_id), user)
    if r["status"] not in ("open", "approved"):
        raise HTTPException(409, {"code": "wish_closed"})
    note = body.note.strip()
    with transaction(conn):
        conn.execute(
            "UPDATE wishes SET status = 'declined', decision_note = ?, decided_by = ?, decided_at = ?, "
            "updated_at = ? WHERE id = ?",
            (note, user["id"], iso(now_utc()), iso(now_utc()), wish_id),
        )
    await _notify(
        [r["user_id"]],
        "Dein Druckwunsch",
        f"„{_title(r)}“ {STATUS_TEXT['declined']}" + (f" {note[:200]}" if note else ""),
        wish_id,
    )
    await _announce(wish_id)
    return public_wish(_load(conn, wish_id), True)


@router.post("/{wish_id}/cancel")
async def cancel(wish_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """The wisher takes back a wish nobody has decided on yet."""
    r = _load(conn, wish_id)
    if not r or r["user_id"] != user["id"]:
        raise HTTPException(404, {"code": "wish_not_found"})
    if r["status"] != "open":
        raise HTTPException(409, {"code": "wish_closed"})
    with transaction(conn):
        conn.execute("UPDATE wishes SET status = 'cancelled', updated_at = ? WHERE id = ?", (iso(now_utc()), wish_id))
    await _announce(wish_id)
    return public_wish(_load(conn, wish_id), user["role"] == "admin")


# --- Following the job ----------------------------------------------------------------------

_seen: dict[tuple[str, int], str] = {}  # (job|order, id) → last status a message carried
SEEN_MAX = 500


def forget_seen() -> None:
    _seen.clear()


def _follow(kind: str, jid: int, status: str) -> list[dict]:
    """Wishes of this job/order that still have another status: update them, return them (runs in a thread)."""
    conn = db.connect()
    try:
        changed = []
        for r in rows(
            conn.execute(
                f"SELECT * FROM wishes WHERE {kind}_id = ? AND status IN ('approved', 'queued', 'printing')", (jid,)
            )
        ):
            if r["status"] == status:
                continue
            conn.execute("UPDATE wishes SET status = ?, updated_at = ? WHERE id = ?", (status, iso(now_utc()), r["id"]))
            changed.append(r)
        return changed
    finally:
        conn.close()


async def on_live(msg: dict) -> None:
    """Hub listener: a job or an order (queue across printers) changed → its wishes take over the status
    (and tell the wisher). Progress messages repeat the same status many times: the database is only asked when
    the status of that job/order changed, and then in a thread, so the event loop (all live updates) doesn't wait."""
    kind = msg.get("type")
    if kind not in ("job", "order"):
        return
    job = msg.get(kind) or {}
    jid, jstatus = job.get("id"), job.get("status")
    status = (JOB_TO_WISH if kind == "job" else ORDER_TO_WISH).get(jstatus)
    if not jid or not status:
        return
    key = (kind, jid)
    if _seen.get(key) == jstatus:
        return
    _seen.pop(key, None)
    _seen[key] = jstatus  # newest last, so trimming drops the oldest
    while len(_seen) > SEEN_MAX:
        _seen.pop(next(iter(_seen)))
    changed = await asyncio.to_thread(_follow, kind, jid, status)
    for r in changed:
        text = (
            STATUS_TEXT[status]
            if jstatus not in ("failed", "cancelled")
            else "Der Druck hat nicht geklappt, er wird neu gestartet."
        )
        await _notify([r["user_id"]], "Dein Druckwunsch", f"„{_title(r)}“ {text}", r["id"])
        await _announce(r["id"])


hub.listeners.append(on_live)
