"""Maintenance reminders (B6): clean the bed, check nozzle and wiper, rods and belts, hotend swap.

The counters come from Plateful's own print history (jobs that ran on the printer since the task was last done),
nothing is asked from or sent to the printer. Prints started elsewhere (printer screen, Bambu Studio) don't count.

- bed: every ~10 prints, and right away after a print rated "bad" for adhesion, first layer or warping.
- nozzle: nozzle and wiper, every ~200 hours. motion: rods/rails and belts, every ~300 hours.
- hotend: no interval, only "swapped on …"; on the U1 with the hint to calibrate the tool offset at the printer.
Intervals are rough values, each one can be changed per printer (0 = no reminder). "Done" resets the counter.
When a print ends and a task is due, one notification per printer (kind "maintenance", never during a print);
again only after "done".
"""

from __future__ import annotations

import json
import logging
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import db, push
from .auth import admin_user, current_user, iso, now_utc
from .db import get_db, row, rows, transaction
from .printers.manager import manager

log = logging.getLogger("plateful.maintenance")
router = APIRouter(prefix="/api/printers", tags=["maintenance"])

# task → (unit, default interval); unit None = only a date, no counter
TASKS: dict[str, tuple[str | None, float]] = {
    "bed": ("prints", 10),
    "nozzle": ("hours", 200),
    "motion": ("hours", 300),
    "hotend": (None, 0),
}
MAX_INTERVAL = {"prints": 1000, "hours": 5000}
# problems of a "bad" rating that usually come from a dirty bed (troubleshoot.PROBLEMS)
BED_PROBLEMS = ("bed_adhesion", "first_layer", "warping")
ENDED = ("done", "failed", "cancelled")
BUSY = ("printing", "preparing", "paused")
TOOL_OFFSET_MODELS = ("snapmaker_u1",)  # toolchangers: after a hotend swap the tool offset is calibrated anew
TEXTS = {"bed": "Druckbett reinigen", "nozzle": "Düse und Wischer prüfen", "motion": "Stangen und Riemen prüfen"}


def _printer(conn: sqlite3.Connection, printer_id: int) -> dict:
    p = row(conn.execute("SELECT id, model, created_at FROM printers WHERE id = ?", (printer_id,)))
    if not p:
        raise HTTPException(404, {"code": "not_found"})
    return p


def status(conn: sqlite3.Connection, printer_id: int) -> dict:
    """All tasks of a printer with counter, interval and whether they are due."""
    p = _printer(conn, printer_id)
    saved = {r["task"]: r for r in rows(conn.execute("SELECT * FROM maintenance WHERE printer_id = ?", (printer_id,)))}
    out = []
    for task, (unit, default) in TASKS.items():
        r = saved.get(task) or {}
        item = {"id": task, "unit": unit, "done_at": r.get("done_at"), "notified": bool(r.get("notified_at"))}
        if unit:
            interval = r.get("interval")
            interval = default if interval is None else interval
            since = r.get("done_at") or ""
            used = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(MAX(0, julianday(finished_at) - julianday(started_at))), 0) * 24 "
                f"FROM jobs WHERE printer_id = ? AND status IN {ENDED} AND started_at IS NOT NULL "
                "AND finished_at IS NOT NULL AND finished_at > ?",
                (printer_id, since),
            ).fetchone()
            value = used[0] if unit == "prints" else round(used[1], 1)
            item.update(
                interval=interval, default=default, used=value, due=bool(interval) and value >= interval, reason=None
            )
            if task == "bed" and _bad_bed_print(conn, printer_id, since):
                item.update(due=True, reason="adhesion")
        else:
            item["tool_offset"] = p["model"] in TOOL_OFFSET_MODELS
        out.append(item)
    return {"printer_id": printer_id, "tasks": out, "due": [t["id"] for t in out if t.get("due")]}


def _bad_bed_print(conn: sqlite3.Connection, printer_id: int, since: str) -> bool:
    for (problems,) in conn.execute(
        "SELECT f.problems FROM print_feedback f JOIN jobs j ON j.id = f.job_id "
        "WHERE j.printer_id = ? AND f.rating = 'bad' AND f.created_at > ? "
        "AND f.id = (SELECT MAX(id) FROM print_feedback WHERE job_id = f.job_id)",
        (printer_id, since),
    ):
        try:
            ids = {p.get("id") if isinstance(p, dict) else p for p in json.loads(problems or "[]")}
        except (ValueError, TypeError):
            continue
        if ids & set(BED_PROBLEMS):
            return True
    return False


def _task(task: str) -> str:
    if task not in TASKS:
        raise HTTPException(404, {"code": "not_found"})
    return task


@router.get("/{printer_id}/maintenance")
def get_maintenance(printer_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return status(conn, printer_id)


@router.post("/{printer_id}/maintenance/{task}/done")
def mark_done(
    printer_id: int, task: str, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    _printer(conn, printer_id)
    with transaction(conn):
        conn.execute(
            "INSERT INTO maintenance(printer_id, task, done_at, done_by) VALUES (?,?,?,?) "
            "ON CONFLICT(printer_id, task) DO UPDATE SET done_at = excluded.done_at, done_by = excluded.done_by, "
            "notified_at = NULL",
            (printer_id, _task(task), iso(now_utc()), user["id"]),
        )
    return status(conn, printer_id)


class IntervalIn(BaseModel):
    interval: float | None = Field(default=None, ge=0)  # None = default, 0 = no reminder


@router.put("/{printer_id}/maintenance/{task}")
def set_interval(
    printer_id: int,
    task: str,
    body: IntervalIn,
    user: dict = Depends(admin_user),
    conn: sqlite3.Connection = Depends(get_db),
):
    _printer(conn, printer_id)
    unit = TASKS[_task(task)][0]
    if not unit or (body.interval is not None and body.interval > MAX_INTERVAL[unit]):
        raise HTTPException(400, {"code": "value_invalid"})
    value = None if body.interval is None else (round(body.interval) if unit == "prints" else round(body.interval, 1))
    with transaction(conn):
        conn.execute(
            "INSERT INTO maintenance(printer_id, task, interval) VALUES (?,?,?) "
            "ON CONFLICT(printer_id, task) DO UPDATE SET interval = excluded.interval, notified_at = NULL",
            (printer_id, task, value),
        )
    return status(conn, printer_id)


# --- Reminder when a print ends --------------------------------------------------------


def due_unnotified(printer_id: int) -> list[str]:
    """Tasks that are due and not reminded of yet; marks them as reminded."""
    conn = db.connect()
    try:
        st = status(conn, printer_id)
        sent = {
            r["task"]
            for r in rows(
                conn.execute(
                    "SELECT task FROM maintenance WHERE printer_id = ? AND notified_at IS NOT NULL", (printer_id,)
                )
            )
        }
        new = [t for t in st["due"] if t not in sent]
        if new:
            with transaction(conn):
                for t in new:
                    conn.execute(
                        "INSERT INTO maintenance(printer_id, task, notified_at) VALUES (?,?,?) "
                        "ON CONFLICT(printer_id, task) DO UPDATE SET notified_at = excluded.notified_at",
                        (printer_id, t, iso(now_utc())),
                    )
        return new
    except HTTPException:
        return []
    finally:
        conn.close()


def reminder_text(tasks: list[str]) -> str:
    return " · ".join(TEXTS[t] for t in tasks) + ". Wenn erledigt, auf der Druckerseite abhaken."


async def on_printer_change(printer_id: int, prev: dict, cur: dict) -> None:
    # after printing.on_printer_change (registered earlier), so the ended job already counts
    if prev.get("status") not in BUSY or cur.get("status") in BUSY or cur.get("status") == "offline":
        return
    tasks = due_unnotified(printer_id)
    if tasks:
        await push.notify_printer("maintenance", printer_id, "Wartung fällig", reminder_text(tasks))


manager.listeners.append(on_printer_change)
