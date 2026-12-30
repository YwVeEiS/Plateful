"""Filament usage per job, for statistics and costs.

At the end of every job the grams from slicing (proportional on cancel) go into `spool_usage`, one row per
filament, priced with the default price per kg. The table keeps its old name; `spool_id` and `booked` stay
from the former Spoolman integration and are no longer filled.
"""

from __future__ import annotations

import json

from . import db, hooks
from .db import get_app_settings, row
from .printers.manager import manager


async def record_job(job_id: int, fraction: float) -> None:
    """Record the usage of a finished, failed or cancelled job (once)."""
    fraction = max(0.0, min(1.0, fraction))
    conn = db.connect()
    try:
        if conn.execute("SELECT 1 FROM spool_usage WHERE job_id = ?", (job_id,)).fetchone():
            return
        j = row(
            conn.execute(
                "SELECT j.*, s.result, s.params FROM jobs j JOIN slices s ON s.id = j.slice_id WHERE j.id = ?",
                (job_id,),
            )
        )
        if not j:
            return
        per_kg = get_app_settings(conn).get("price_per_kg") or 0
        result = json.loads(j["result"] or "{}")
        mapping = json.loads(j["mapping"] or "[]")
        grams = result.get("grams") or []
        colors = result.get("colors") or (json.loads(j["params"] or "{}").get("colors") or [])
        pid = j["printer_id"]
        adapter = manager.adapters.get(pid)
        tools = {t["index"]: t for t in ((adapter.state.get("tools") if adapter else None) or [])}
        for i, g in enumerate(grams):
            tool = mapping[i] if i < len(mapping) else (0 if i == 0 else -1)
            if tool is None or tool < 0 or not g:
                continue
            used = round(float(g) * fraction, 2)
            if used <= 0:
                continue
            t = tools.get(tool)
            conn.execute(
                "INSERT INTO spool_usage(job_id, printer_id, tool, filament, material, color, grams, cost, booked) "
                "VALUES (?,?,?,?,?,?,?,?,1)",
                (
                    job_id,
                    pid,
                    tool,
                    i,
                    t.get("type") if t else None,
                    colors[i] if i < len(colors) else (t.get("color") if t else None),
                    used,
                    round(used * per_kg / 1000, 3),
                ),
            )
        conn.commit()
    finally:
        conn.close()


async def _on_job_ended(job_id: int, slice_id: int, share: float) -> None:
    await record_job(job_id, share)


hooks.job_ended.append(_on_job_ended)
