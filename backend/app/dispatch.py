"""Hands waiting orders (orders.py) to the next free fitting printer.

Runs after every change that matters (new or changed order, printer state, spools, "Plate is clear", a slice or a
job of an order ending) and goes through the waiting orders by position. A printer is a candidate when it is
online and idle or finished, has no active Plateful job, isn't reserved by another order, is allowed for the order,
its bed holds the arrangement, its nozzle fits (fibre filled material → hardened) and it has every wished filament
loaded (printers/matching.py). Among the candidates the one with the closest colours wins, then the one free the
longest. Then the order is sliced for that printer (printing.start_slice). After slicing:

- a reason to look first (nozzle too soft) → "ready" with that reason,
- printer with "Use the next free plate" (settings.auto_start) and the plate is clear → starts right away,
- otherwise "ready" and a notification "‹Name› is ready for ‹Printer› – plate clear? Start".

Nothing ever starts without the plate being confirmed clear (printing._ensure_can_start). In local mode (Android,
Mac) this only runs while the local server runs.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import time

from fastapi import HTTPException

from . import config, db, hooks, printing, push
from .auth import iso, now_utc
from .db import row, rows
from .engine import catalog, nozzle, scene
from .engine.profiles import PROFILE_ERRORS, first_value
from .live import hub
from .printers import matching
from .printers.manager import manager

log = logging.getLogger("plateful.dispatch")

FREE = ("idle", "finished")
BED_MARGIN = 0.5  # mm the arrangement may stick out (rounding in the web app)
free_since: dict[int, float] = {}  # printer → when it became free (the one free longest goes first)


# --- Orders in the queue (orders.py has the API) --------------------------------------------------


def load_order(conn, order_id: int) -> dict | None:
    return row(conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)))


def set_order(conn, order_id: int, **values) -> None:
    values["updated_at"] = iso(now_utc())
    cols = ", ".join(f"{k} = ?" for k in values)
    conn.execute(f"UPDATE orders SET {cols} WHERE id = ?", (*values.values(), order_id))


async def _announce(order_id: int) -> None:
    """Tell orders.py (hooks.order_changed), which sends the order over the live channel."""
    for fn in list(hooks.order_changed):
        await fn(order_id)


# --- What a printer offers -----------------------------------------------------------------------


@functools.lru_cache(maxsize=64)
def _machine(model_id: str) -> dict:
    return catalog.machine_flat(catalog.model(model_id))


def bed_of(model_id: str) -> tuple[float, float, float | None] | None:
    """Bed width, depth and printable height in mm (None if the profile is missing)."""
    try:
        flat = _machine(model_id)
        w, d = scene.bed_size(flat)
        try:
            h = float(first_value(flat.get("printable_height")))
        except (TypeError, ValueError):
            h = None
        return w, d, h
    except PROFILE_ERRORS:  # engine or profile missing: don't block the queue on it
        return None


def hard_nozzle(model_id: str, settings: dict, state: dict) -> bool:
    """Hardened nozzle: the printer setting, what the printer reports, otherwise the profile."""
    t = nozzle.effective_type(settings, state)
    if t:
        return t == "hardened_steel"
    try:
        return nozzle.machine_hrc(_machine(model_id), None) >= 40
    except PROFILE_ERRORS:
        return False


def _tools(pid: int) -> list[dict]:
    a = manager.adapters.get(pid)
    return list((a.state.get("tools") if a else None) or [])


def check(order: dict, pid: int) -> tuple[tuple[list[int], float] | None, str | None]:
    """Does the printer fit the order (regardless of being busy)? → ((mapping, score), None) or (None, reason)."""
    prow = manager.rows.get(pid)
    if not prow:
        return None, "printer_not_found"
    allowed = json.loads(order["allowed"] or "[]")
    if allowed and pid not in allowed:
        return None, "not_allowed"
    if pid in json.loads(order["skipped"] or "[]"):
        return None, "skipped"
    spec = json.loads(order["spec"] or "{}")
    wants = json.loads(order["wants"] or "[]")
    b = spec.get("bounds")
    bed = bed_of(prow["model"])
    if b and bed:
        w, d, h = b[2] - b[0], b[3] - b[1], b[4]
        if w > bed[0] + BED_MARGIN or d > bed[1] + BED_MARGIN or (bed[2] and h > bed[2] + BED_MARGIN):
            return None, "bed_small"
    a = manager.adapters.get(pid)
    state = a.state if a else {}
    if any(matching.needs_hardened(w.get("type")) for w in wants) and not hard_nozzle(
        prow["model"], prow.get("settings") or {}, state
    ):
        return None, "nozzle_soft"
    got = matching.fit(wants, _tools(pid), order["color_mode"])
    if not got:
        return None, "filament_missing"
    return got, None


def fitting(order: dict) -> dict:
    """For the queue page: which printers could take a waiting order and, if none, what is missing."""
    fits, reasons = [], {}
    for pid in list(manager.rows):
        got, reason = check(order, pid)
        if got:
            fits.append(pid)
        else:
            reasons[pid] = reason
    out = {"fits": fits, "missing": None}
    if not fits and manager.rows:
        all_tools = [t for pid in manager.rows for t in _tools(pid)]
        if any(r == "filament_missing" for r in reasons.values()) or not reasons:
            out["missing"] = matching.missing(json.loads(order["wants"] or "[]"), all_tools, order["color_mode"])
        out["why"] = sorted(set(reasons.values()))
    return out


def _busy(conn) -> set[int]:
    """Printers that can't take an order now: reserved, a Plateful job is waiting or running, not free."""
    taken = {
        r[0]
        for r in conn.execute(
            "SELECT printer_id FROM orders WHERE status IN ('slicing','ready','sending') AND printer_id IS NOT NULL"
        )
    }
    taken |= {
        r[0]
        for r in conn.execute(
            "SELECT printer_id FROM jobs WHERE status IN ('queued','sending','printing') AND printer_id IS NOT NULL"
        )
    }
    for pid in list(manager.rows):
        a = manager.adapters.get(pid)
        if not a or a.state.get("status") not in FREE:
            taken.add(pid)
    return taken


def choose(order: dict, busy: set[int]) -> tuple[int, list[int]] | None:
    """Best free printer for an order: closest colours, then free the longest."""
    best = None
    for pid in list(manager.rows):
        if pid in busy:
            continue
        got, _ = check(order, pid)
        if not got:
            continue
        key = (got[1], free_since.get(pid, 0.0), pid)
        if best is None or key < best[0]:
            best = (key, pid, got[0])
    return (best[1], best[2]) if best else None


# --- Running -------------------------------------------------------------------------------------

_lock = asyncio.Lock()
_task: asyncio.Task | None = None
_again = False
enabled = True  # tests switch the automatic runs off and call run() themselves


def kick() -> None:
    """Look at the queue soon (several kicks in a row run once)."""
    global _task, _again
    if not enabled:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    if _task and not _task.done():
        _again = True
        return
    _task = loop.create_task(_runner())


async def _runner() -> None:
    global _again
    while True:
        _again = False
        await asyncio.sleep(0.3)
        try:
            await run()
        except Exception:  # noqa: BLE001 – task boundary: the queue runner must survive one bad run
            log.exception("Queue across printers")
        if not _again:
            break


def _recover(conn) -> tuple[list[int], list[int]]:
    """Orders whose printer went away or whose slice got lost (restart, cleaned up) → waiting again.
    Returns (changed orders, slices of orders that ended without on_slice_end having run)."""
    changed, ended = [], []
    running = _running_slices()
    for o in rows(conn.execute("SELECT * FROM orders WHERE status IN ('slicing', 'ready')")):
        s = (
            row(conn.execute("SELECT status, result, error FROM slices WHERE id = ?", (o["slice_id"],)))
            if o["slice_id"]
            else None
        )
        a = manager.adapters.get(o["printer_id"]) if o["printer_id"] else None
        gone = not a or a.state.get("status") == "offline"
        lost = not s
        if (
            o["status"] == "slicing"
            and s
            and s["status"] in ("done", "failed", "cancelled")
            and o["slice_id"] not in running
        ):
            restart = s["status"] == "failed" and json.loads(s["error"] or "{}").get("detail") == "restart"
            if restart or s["status"] == "cancelled":
                lost = True
            elif not gone:
                ended.append(o["slice_id"])
        if o["status"] == "ready" and s:
            out = json.loads(s["result"] or "{}").get("output")
            lost = lost or not out or not (config.SLICES_DIR / str(o["slice_id"]) / out).exists()
        if gone or lost:
            set_order(
                conn,
                o["id"],
                status="waiting",
                printer_id=None,
                slice_id=None,
                reason="printer_offline" if gone else None,
            )
            changed.append(o["id"])
    return changed, ended


def _running_slices() -> set[int]:
    return set(printing._slice_tasks)


def _auto(pid: int) -> bool:
    return bool(((manager.rows.get(pid) or {}).get("settings") or {}).get("auto_start"))


def _can_auto_start(pid: int) -> bool:
    pub = manager.public(pid) or {}
    return _auto(pid) and pub.get("plate_clear") and (pub.get("state") or {}).get("status") in FREE


def _warm_machines() -> None:
    """Load the printers' machine profiles once (Orca profile files, flattened): then check() only uses the cache."""
    for prow in list(manager.rows.values()):
        try:
            _machine(prow["model"])
        except PROFILE_ERRORS:  # engine missing: bed_of() handles it
            pass


async def run() -> None:
    async with _lock:
        await asyncio.to_thread(_warm_machines)
        conn = db.connect()
        try:
            changed, ended = _recover(conn)
            busy = _busy(conn)
            plan = []
            for o in rows(conn.execute("SELECT * FROM orders WHERE status = 'waiting' ORDER BY position, id")):
                got = choose(o, busy)
                if got:
                    busy.add(got[0])
                    plan.append((o, *got))
            auto = [
                o
                for o in rows(
                    conn.execute("SELECT * FROM orders WHERE status = 'ready' AND reason IS NULL ORDER BY position, id")
                )
                if _can_auto_start(o["printer_id"])
            ]
        finally:
            conn.close()
        for i in changed:
            await _announce(i)
        for sid in ended:
            await on_slice_end(sid)
        for o, pid, mapping in plan:
            await _slice_for(o, pid, mapping)
        for o in auto:
            conn = db.connect()
            try:
                await _try_start(conn, o)
            finally:
                conn.close()


def _slice_body(order: dict, pid: int, mapping: list[int]):
    """Slice request for this printer: the order's settings, mapping from the wished filaments, bed plate from the
    printer settings, arrangement moved to the middle of this bed."""
    spec = json.loads(order["spec"] or "{}")
    edit = spec.get("edit")
    if edit:
        bed = bed_of(manager.rows[pid]["model"])
        old = spec.get("bed")
        b = spec.get("bounds")
        if bed and b:
            dx, dy = bed[0] / 2 - (b[0] + b[2]) / 2, bed[1] / 2 - (b[1] + b[3]) / 2
        elif bed and old:  # copies: same place relative to the middle of the bed
            dx, dy = (bed[0] - old[0]) / 2, (bed[1] - old[1]) / 2
        else:
            dx = dy = 0.0
        if abs(dx) > 0.001 or abs(dy) > 0.001:
            edit = scene.shift_edit(edit, dx, dy)
    return printing.SliceIn(
        file_id=order["file_id"],
        printer_id=pid,
        plate=spec.get("plate", 1),
        use_creator=bool(spec.get("use_creator")),
        basic=spec.get("basic") or {},
        advanced=spec.get("advanced") or {},
        mapping=mapping,
        thumbnail=spec.get("thumbnail"),
        edit=edit,
        paint=spec.get("paint"),
        parts=spec.get("parts"),
        mixes=spec.get("mixes") or [],
        base_filament=spec.get("base_filament"),
        process_profile=spec.get("process_profile"),
        filament_profiles=spec.get("filament_profiles") or [],
    )


async def _slice_for(order: dict, pid: int, mapping: list[int]) -> None:
    conn = db.connect()
    try:
        cur = load_order(conn, order["id"])
        if not cur or cur["status"] != "waiting":
            return
        user = row(conn.execute("SELECT * FROM users WHERE id = ?", (order["user_id"],)))
        set_order(conn, order["id"], status="slicing", printer_id=pid, reason=None)
        try:
            if not user:
                raise HTTPException(404, {"code": "user_not_found"})
            s = await printing.start_slice(conn, user, _slice_body(order, pid, mapping), order_id=order["id"])
            set_order(conn, order["id"], slice_id=s["id"])
        except HTTPException as e:
            code = e.detail.get("code", "slice_failed") if isinstance(e.detail, dict) else "slice_failed"
            log.warning("Order %s on printer %s: %s", order["id"], pid, code)
            set_order(conn, order["id"], status="failed", reason=code)
        except Exception:  # noqa: BLE001 – any other error fails this order, not the whole queue
            log.exception("Order %s", order["id"])
            set_order(conn, order["id"], status="failed", reason="slice_failed")
    finally:
        conn.close()
    await _announce(order["id"])


async def start(conn, order: dict, plate_confirmed: bool) -> dict:
    """Start a ready order on its printer (HTTPException if it can't, e.g. 409 plate_not_clear)."""
    s = row(conn.execute("SELECT * FROM slices WHERE id = ?", (order["slice_id"],)))
    if not s:
        raise HTTPException(409, {"code": "slice_missing"})
    options = json.loads(order["spec"] or "{}").get("options") or {}
    job = await printing._new_job(conn, s, order["user_id"], "print", options, plate_confirmed)
    set_order(conn, order["id"], status="sending", job_id=job["id"], reason=None)
    await _announce(order["id"])
    return job


async def _try_start(conn, order: dict) -> bool:
    """Auto start on a printer with "Use the next free plate": only with the plate confirmed clear."""
    try:
        await start(conn, order, False)
        return True
    except HTTPException as e:
        code = e.detail.get("code") if isinstance(e.detail, dict) else None
        if code != "plate_not_clear":
            set_order(conn, order["id"], reason=code or "send_failed")
            await _announce(order["id"])
        return False


def _printer_name(pid: int | None) -> str:
    return ((manager.rows.get(pid) or {}).get("name") or "") if pid else ""


async def on_slice_end(sid: int) -> None:
    """The slice of an order is done (or failed): start it, or ask."""
    conn = db.connect()
    try:
        s = row(conn.execute("SELECT * FROM slices WHERE id = ?", (sid,)))
        o = row(conn.execute("SELECT * FROM orders WHERE slice_id = ? AND status = 'slicing'", (sid,)))
        if not s or not o:
            return
        title = f"„{o['name']}“"
        printer = _printer_name(o["printer_id"])
        if s["status"] != "done":
            err = json.loads(s["error"] or "{}") if s["error"] else {}
            set_order(conn, o["id"], status="failed", reason=err.get("code") or "slice_failed")
            await _announce(o["id"])
            await push.notify(
                "problem",
                "Auftrag nicht gesliced",
                f"{title} ließ sich für {printer} nicht slicen.",
                "#/queue",
                f"order-{o['id']}",
                user_id=o["user_id"],
            )
            kick()
            return
        reason = printing._hold_reason(s)
        set_order(conn, o["id"], status="ready", reason=reason)
        o = load_order(conn, o["id"])
        started = False
        if not reason and _can_auto_start(o["printer_id"]):
            started = await _try_start(conn, o)
        if not started:
            await _announce(o["id"])
            if reason:
                await push.notify(
                    "problem",
                    "Auftrag wartet auf dich",
                    f"{title} ist für {printer} bereit, bitte vorher ansehen.",
                    f"#/queue?order={o['id']}",
                    f"order-{o['id']}",
                    user_id=o["user_id"],
                )
            else:
                await push.notify(
                    "queue",
                    f"{title} ist bereit für {printer}",
                    "Platte frei? Dann starten.",
                    f"#/queue?start={o['id']}",
                    f"order-{o['id']}",
                    user_id=o["user_id"],
                )
    finally:
        conn.close()


JOB_TO_ORDER = {
    "sending": "sending",
    "printing": "printing",
    "done": "done",
    "failed": "failed",
    "cancelled": "cancelled",
}


async def on_job(job: dict) -> None:
    """The order follows its job (printing, done, failed, cancelled)."""
    status = JOB_TO_ORDER.get(job.get("status"))
    if not status or not job.get("id"):
        return
    conn = db.connect()
    try:
        o = row(
            conn.execute("SELECT * FROM orders WHERE job_id = ? AND status IN ('sending', 'printing')", (job["id"],))
        )
        if not o or o["status"] == status:
            return
        reason = ((job.get("error") or {}).get("code") or "printer_error") if status == "failed" else None
        set_order(conn, o["id"], status=status, reason=reason)
    finally:
        conn.close()
    await _announce(o["id"])
    if status not in ("sending", "printing"):
        kick()


async def on_live(msg: dict) -> None:
    """Hub listener: slices and jobs of orders (handled in their own task, not inside the broadcast)."""
    t = msg.get("type")
    if t == "slice":
        s = msg.get("slice") or {}
        if (s.get("params") or {}).get("order") and s.get("status") in ("done", "failed", "cancelled"):
            asyncio.get_running_loop().create_task(on_slice_end(s["id"]))
    elif t == "job":
        asyncio.get_running_loop().create_task(on_job(msg.get("job") or {}))


async def on_printer_change(printer_id: int, prev: dict, cur: dict) -> None:
    if cur.get("status") in FREE and prev.get("status") not in FREE:
        free_since[printer_id] = time.time()
    kick()


async def on_tools(printer_id: int, tools: list) -> None:
    kick()


hub.listeners.append(on_live)
manager.listeners.append(on_printer_change)
manager.tool_listeners.append(on_tools)
