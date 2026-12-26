"""Spool swaps during a print (planned at the job's start, engine/swaps.py): tell the user when to swap, and go on
right away when the printer reaches the swap's pause and the swap is confirmed.

State of a swap (jobs.options["swaps"][i]["state"], in the database so a restart keeps it):

    pending → due (old colour finished or the pause is near, notified) → confirmed ("Getauscht")
            → resuming (Plateful sent "resume" at the pause) → done (the printer prints again)
    pending/due → waiting (paused at the swap's pause without confirmation, notified) → confirmed → …

"live" swaps (AMS: the old filament has left the toolhead) can be swapped and confirmed while printing; the pause
then lasts only seconds. Otherwise (U1: the parked tool keeps its filament; Bambu: the old filament is still in the
toolhead) the user swaps in the pause.
Only the next open swap (lowest n) can match a pause. Plateful resumes on its own only in that swap's pause: paused
on its layer, no error, no other pause stage (the user's, the AMS's, a runout …) and nobody paused it in Plateful in
the last two minutes. Pauses for any other reason are left alone. "Getauscht" tapped while the printer stands on
the swap's layer resumes too: that is the user's own decision.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from . import db, push
from .auth import current_user
from .db import get_db, row
from .engine.swaps import color_name
from .live import hub
from .printers.base import PrinterError
from .printers.manager import load_row, manager
from .printers.slots import fingerprint
from .printers.types import PrinterState

log = logging.getLogger("plateful.swaps")
router = APIRouter(prefix="/api", tags=["printing"])

HEADS_UP = 10 * 60  # s: tell about a pause this long before it comes
MANUAL_PAUSE = 120  # s: a pause in Plateful this recent is the user's, not the swap's
RESUME_WAIT = 45  # s: still paused this long after "resume": tell the user
OUR_STAGES = (None, "", "paused_gcode", "working")  # pause stages a planned G-code pause may report
_current: dict[int, dict] = {}  # printer → the next open swap of its print (for push.py)
_tasks: set[asyncio.Task] = set()


def _job(conn: sqlite3.Connection, printer_id: int) -> dict | None:
    return row(
        conn.execute(
            "SELECT * FROM jobs WHERE printer_id = ? AND status = 'printing' ORDER BY id DESC LIMIT 1", (printer_id,)
        )
    )


def _save(conn: sqlite3.Connection, job: dict, opts: dict) -> None:
    conn.execute("UPDATE jobs SET options = ? WHERE id = ?", (json.dumps(opts), job["id"]))
    job["options"] = json.dumps(opts)


def next_open(planned: list[dict]) -> dict | None:
    return min((s for s in planned if s.get("state") != "done"), key=lambda s: s["n"], default=None)


def on_layer(s: dict, cur: Mapping[str, Any]) -> bool:
    """Paused on the swap's layer (the printer may report the layer before the pause's one)."""
    layer = cur.get("layer")
    return cur.get("status") == "paused" and layer is not None and s["pause"] - 1 <= layer <= s["pause"]


def at_pause(printer_id: int, s: dict, cur: Mapping[str, Any]) -> bool:
    """The printer stands in this swap's pause, and not in one for another reason: may be resumed on its own."""
    if not on_layer(s, cur) or cur.get("error") or cur.get("stage") not in OUR_STAGES:
        return False
    return time.time() - push.manual_pause.get(printer_id, 0) > MANUAL_PAUSE


def pause_expected(printer_id: int, cur: dict) -> bool:
    """For push.py: this pause is the planned swap, it gets its own notification."""
    s = _current.get(printer_id)
    return s is not None and at_pause(printer_id, s, cur)


def eta(s: dict, cur: Mapping[str, Any]) -> float | None:
    """Seconds until the swap's pause, from the remaining time spread over the remaining layers."""
    layer, layers, rest = cur.get("layer"), cur.get("layers"), cur.get("remaining")
    if not layer or not layers or rest is None or layers <= layer:
        return None
    return max(0.0, rest * (s["pause"] - layer) / (layers - layer))


def is_free(s: dict, cur: Mapping[str, Any]) -> bool:
    """A live swap's old filament has left the toolhead: the slot can be swapped now."""
    free, layer = s.get("free"), cur.get("layer") or 0
    if not s.get("live") or free is None:
        return False
    active = cur.get("active_tool")
    return layer > free or (layer == free and active is not None and active != s["tool"])


def _slot_label(printer_id: int, tool: int) -> str:
    a = manager.adapters.get(printer_id)
    for t in (a.state.get("tools") if a else None) or []:
        if t.get("index") == tool:
            return str(t.get("label") or tool + 1)
    return str(tool + 1)


def _name(printer_id: int) -> str:
    caps = manager.adapters[printer_id].capabilities() if printer_id in manager.adapters else {}
    return "Werkzeug" if caps.get("filament_system") == "toolchanger" else "Slot"


def _actions(job_id: int, s: dict) -> list[dict]:
    return [{"action": "swapped", "title": "Getauscht", "post": f"/api/jobs/{job_id}/swaps/{s['n']}/done", "body": {}}]


async def _tell(kind: str, printer_id: int, job_id: int, s: dict, cur: Mapping[str, Any]) -> None:
    slot = f"{_name(printer_id)} {_slot_label(printer_id, s['tool'])}"
    color = color_name(s.get("to_color"))
    tag = f"printer-{printer_id}-swap-{s['n']}"
    if kind == "swap_now":
        await push.notify_printer(
            "swap",
            printer_id,
            "Spule tauschen",
            f"{slot} jetzt gegen {color} tauschen. Danach „Getauscht“ tippen, dann druckt er ohne Halt weiter.",
            tag,
            actions=_actions(job_id, s),
        )
    elif kind == "heads_up":
        secs = eta(s, cur)
        when = f"in ca. {max(1, round(secs / 60))} min" if secs is not None else "bald"
        await push.notify_printer(
            "swap",
            printer_id,
            "Spulenwechsel kommt",
            f"Bei Schicht {s['pause']} ({when}) pausiert der Drucker: {slot} gegen {color} tauschen.",
            tag,
        )
    elif kind == "waiting":
        how = (
            f"{slot} gegen {color} tauschen"
            if s.get("live")
            else f"Am Display entladen, {slot} gegen {color} tauschen und laden"
        )
        await push.notify_printer(
            "swap",
            printer_id,
            "Pausiert: Spule tauschen",
            f"{how}, dann „Getauscht“ tippen oder am Drucker fortsetzen.",
            tag,
            actions=_actions(job_id, s),
        )
    await hub.broadcast({"type": "swap", "printer_id": printer_id, "job_id": job_id, "kind": kind, "swap": s})


def step(printer_id: int, s: dict, prev: Mapping[str, Any], cur: Mapping[str, Any], current: bool) -> str | None:
    """Next state of one swap for a new printer state; → what to do ("resume", "swap_now", "heads_up",
    "waiting", "done") or None. Changes s["state"]. current: the next open swap (only it can match a pause)."""
    st = s.get("state", "pending")
    status, layer = cur.get("status"), cur.get("layer") or 0
    if st == "done":
        return None
    if current and at_pause(printer_id, s, cur):
        if st == "confirmed":
            s["state"] = "resuming"
            return "resume"
        if st in ("pending", "due"):
            s["state"] = "waiting"
            return "waiting"
        return None
    if current and status == "printing":
        resumed = prev.get("status") == "paused" and st in ("waiting", "confirmed") and s["pause"] - 1 <= layer
        if st == "resuming" or resumed or layer > s["pause"]:
            s["state"] = "done"  # went on (resumed by Plateful or at the printer, or the pause was passed)
            return "done"
    if st == "pending" and status == "printing":
        if s.get("live"):
            if is_free(s, cur):
                s["state"] = "due"
                return "swap_now"
            return None
        secs = eta(s, cur)
        if layer > s["after"] or (secs is not None and secs <= HEADS_UP):
            s["state"] = "due"
            return "heads_up"
    return None


async def _resume(printer_id: int, job_id: int, n: int) -> None:
    """Send "resume"; if the printer still stands in the pause a little later, the swap waits again."""
    a = manager.adapters.get(printer_id)
    ok = False
    if a:
        try:
            await a.command("resume")
            ok = True
        except PrinterError as e:
            log.warning("Printer %s: resume after the swap: %s", printer_id, e)
    if ok:
        await asyncio.sleep(RESUME_WAIT)
    await _check_resumed(printer_id, job_id, n)


async def _check_resumed(printer_id: int, job_id: int, n: int) -> None:
    conn = db.connect()
    try:
        job = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
        opts = json.loads(job["options"] or "{}") if job else {}
        s = next((x for x in opts.get("swaps") or [] if x.get("n") == n), None)
        a = manager.adapters.get(printer_id)
        cur = dict(a.state) if a else {}
        if not job or not s or s.get("state") != "resuming" or cur.get("status") != "paused":
            return
        s["state"] = "waiting"
        _save(conn, job, opts)
    finally:
        conn.close()
    await _tell("waiting", printer_id, job_id, s, cur)
    await hub.broadcast({"type": "swaps", "printer_id": printer_id, "job_id": job_id, "swaps": opts["swaps"]})


def _start_resume(printer_id: int, job_id: int, n: int) -> None:
    t = asyncio.create_task(_resume(printer_id, job_id, n))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


async def on_progress(printer_id: int, prev_state: Mapping[str, Any], state: PrinterState) -> None:
    prev, cur = dict(prev_state), dict(state)
    if cur.get("status") not in ("printing", "paused"):
        _current.pop(printer_id, None)
        return
    conn = db.connect()
    try:
        job = _job(conn, printer_id)
        opts = json.loads(job["options"] or "{}") if job else {}
        planned = opts.get("swaps") or []
        if not job or not planned:
            _current.pop(printer_id, None)
            return
        todo = []
        first = next_open(planned)
        for s in sorted(planned, key=lambda x: x["n"]):
            what = step(printer_id, s, prev, cur, current=s is first)
            if what:
                todo.append((what, s))
        nxt = next_open(planned)
        if nxt:
            _current[printer_id] = nxt
        else:
            _current.pop(printer_id, None)
        if todo:
            _save(conn, job, opts)
    finally:
        conn.close()
    for what, s in todo:
        if what == "resume":
            _start_resume(printer_id, job["id"], s["n"])
        elif what != "done":
            await _tell(what, printer_id, job["id"], s, cur)
    if todo:
        await hub.broadcast({"type": "swaps", "printer_id": printer_id, "job_id": job["id"], "swaps": planned})


async def _write_slot(conn: sqlite3.Connection, printer_id: int, s: dict) -> None:
    """AMS: the printer doesn't read a swapped spool during the print; set its material and colour as by hand
    (slots.py), so the printer, its screen and Plateful show the new spool. The printer may refuse it during a
    print: that only changes what is shown, not the print (the G-code has the temperatures)."""
    a = manager.adapters.get(printer_id)
    prow = load_row(conn, printer_id)
    if not a or not prow or not s.get("to_color") or a.capabilities().get("filament_swap") != "live":
        return
    reported = a.reported_tools or a.state.get("tools") or []
    tool = next((t for t in reported if t.get("index") == s["tool"]), None)
    if not tool:
        return
    entry = {
        "type": (s.get("type") or tool.get("type") or "PLA").upper(),
        "color": s["to_color"],
        "sub_type": tool.get("sub_type"),
        "vendor": None,
        "profile": None,
        "fp": fingerprint(tool),
    }
    try:  # same material only: keep the slot's filament id instead of a generic one
        await a.set_filament(s["tool"], entry, {"bambu_id": tool.get("bambu_id")})
    except PrinterError as e:
        log.warning("Printer %s: slot %s after the swap: %s", printer_id, s["tool"], e)
    settings = prow["settings"]
    settings.setdefault("slots", {})[str(s["tool"])] = entry
    await manager.save_settings(conn, printer_id, settings)


def _load(conn: sqlite3.Connection, job_id: int, n: int) -> tuple[dict, dict, dict]:
    job = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
    if not job:
        raise HTTPException(404, {"code": "job_not_found"})
    opts = json.loads(job["options"] or "{}")
    s = next((x for x in opts.get("swaps") or [] if x.get("n") == n), None)
    if not s:
        raise HTTPException(404, {"code": "swap_not_found"})
    return job, opts, s


@router.post("/jobs/{job_id}/swaps/{n}/done")
async def swap_done(
    job_id: int, n: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """ "Getauscht": the new spool is in. In the swap's pause the printer goes on right away, before it the pause
    will only last seconds (live swaps)."""
    job, opts, s = _load(conn, job_id, n)
    if job["status"] != "printing":
        raise HTTPException(409, {"code": "job_not_running"})
    if s.get("state") in ("done", "resuming", "confirmed"):
        return {"swap": s}
    a = manager.adapters.get(job["printer_id"])
    current = next_open(opts["swaps"])
    here = a is not None and current is not None and current["n"] == n and on_layer(s, a.state)
    if not here and not s.get("live"):
        raise HTTPException(409, {"code": "swap_in_pause"})  # the parked tool / loaded filament: only in the pause
    if not here and s.get("state") != "due":
        raise HTTPException(409, {"code": "swap_not_due"})  # the old colour is still needed
    s["state"] = "confirmed"
    _save(conn, job, opts)
    await _write_slot(conn, job["printer_id"], s)
    # the pause may have come meanwhile: look again (on_progress may already be past it)
    job, opts, s = _load(conn, job_id, n)
    current = next_open(opts["swaps"])
    if (
        s.get("state") == "confirmed"
        and a
        and current is not None
        and current["n"] == n
        and on_layer(s, a.state)
    ):
        s["state"] = "resuming"
        _save(conn, job, opts)
        _start_resume(job["printer_id"], job_id, n)
    await hub.broadcast({"type": "swaps", "printer_id": job["printer_id"], "job_id": job_id, "swaps": opts["swaps"]})
    return {"swap": s}


manager.progress_listeners.append(on_progress)
push.pause_expected = pause_expected
