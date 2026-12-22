"""Printer state changes → jobs (done, failed, cancelled; hooks for the rest), and the cleanup of old slices."""

from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter

from .. import config, db, hooks
from ..db import rows
from ..printers.base import BUSY
from ..printers.manager import manager
from ..printers.types import PrinterState
from . import jobs
from .common import _now, _slice_tasks, log

router = APIRouter(prefix="/api", tags=["printing"])


async def on_printer_change(printer_id: int, prev: Mapping[str, Any], cur: PrinterState) -> None:
    conn = db.connect()
    changed = []
    ended: list[tuple[int, float]] = []  # (job, printed share) for the usage
    try:
        done_rows = rows(
            conn.execute("SELECT * FROM jobs WHERE printer_id = ? AND status IN ('printing')", (printer_id,))
        )
        for j in done_rows:
            if not jobs._matches(j, cur):
                # printer prints something else and our job is no longer on → cancelled
                if cur.get("status") in ("printing", "preparing") and prev.get("status") not in (None, "offline"):
                    jobs._set_job(conn, j["id"], status="cancelled", finished_at=_now())
                    changed.append(j["id"])
                continue
            st = cur.get("status")
            part = prev.get("progress") or cur.get("progress") or 0
            if st == "finished" and prev.get("status") in BUSY:
                # only after the printer ran it: right after sending, Bambu reports the new file while still FINISH
                jobs._set_job(conn, j["id"], status="done", finished_at=_now())
                changed.append(j["id"])
                ended.append((j["id"], 1.0))
            elif st == "error":
                jobs._set_job(
                    conn,
                    j["id"],
                    status="failed",
                    error=json.dumps({"code": "printer_error", "detail": str(cur.get("error") or "")}),
                    finished_at=_now(),
                )
                changed.append(j["id"])
                ended.append((j["id"], part))
            elif st == "idle" and prev.get("status") in ("printing", "paused", "preparing"):
                jobs._set_job(conn, j["id"], status="cancelled", finished_at=_now())
                changed.append(j["id"])
                ended.append((j["id"], part))
    finally:
        conn.close()
    for jid in changed:
        await jobs._broadcast_job(jid)
    for jid, part in ended:
        sid = next(j["slice_id"] for j in done_rows if j["id"] == jid)
        await hooks.run(hooks.job_ended, jid, sid, part, what="job_ended")  # stats, spools


async def _jobs_updated(printer_id: int, prev: Mapping[str, Any], cur: PrinterState) -> None:
    await hooks.run(hooks.jobs_updated, printer_id, prev, cur, what="jobs_updated")  # calibration, maintenance


manager.listeners.append(on_printer_change)


manager.listeners.append(_jobs_updated)  # right after: the jobs are up to date


SLICE_KEEP_HOURS = 48


REPEAT_KEEP_DAYS = 7  # result of a print stays this long after it ended, for "Print again" without slicing


def cleanup_slices(conn) -> int:
    """Delete old slice folders unless they belong to a job that can still start or ended in the last days.
    After a restart mark hanging slices as cancelled."""
    running = ",".join(str(i) for i in _slice_tasks) or "0"
    conn.execute(
        "UPDATE slices SET status = 'failed', error = ?, finished_at = ? "
        f"WHERE status IN ('queued', 'slicing', 'device') AND id NOT IN ({running})",
        (json.dumps({"code": "slice_failed", "detail": "restart"}), _now()),
    )
    keep = {
        r[0]
        for r in conn.execute(
            "SELECT slice_id FROM jobs WHERE status IN ('queued', 'sending', 'printing', 'uploaded', 'failed') "
            "OR finished_at > datetime('now', ?) "
            "UNION SELECT slice_id FROM orders WHERE status IN ('slicing', 'ready') AND slice_id IS NOT NULL",
            (f"-{REPEAT_KEEP_DAYS} days",),
        )
    }
    old = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM slices WHERE created_at < datetime('now', ?)", (f"-{SLICE_KEEP_HOURS} hours",)
        )
    ]
    removed = 0
    for sid in old:
        if sid in keep:
            continue
        d = config.SLICES_DIR / str(sid)
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
    # folders without a database entry (e.g. after a reset)
    if config.SLICES_DIR.exists():
        ids = {r[0] for r in conn.execute("SELECT id FROM slices")}
        for d in config.SLICES_DIR.iterdir():
            if d.is_dir() and d.name.isdigit() and int(d.name) not in ids:
                shutil.rmtree(d, ignore_errors=True)
                removed += 1
    conn.commit()
    return removed


def _cleanup_once() -> None:
    conn = db.connect()
    try:
        n = cleanup_slices(conn)
        if n:
            log.info("Cleaned up: %d old slice folders", n)
    except Exception:  # noqa: BLE001 – housekeeping must not stop the cleanup loop
        log.exception("Cleanup")
    finally:
        conn.close()


async def cleanup_loop() -> None:
    while True:
        await asyncio.to_thread(_cleanup_once)  # deletes whole slice folders: not in the event loop
        await asyncio.sleep(6 * 3600)
