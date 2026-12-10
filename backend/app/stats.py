"""History, statistics and costs of the prints from Plateful.

Based on the jobs (`jobs`) and the usage per tool (`spool_usage`, see spools.py).
For older jobs without usage rows the statistics use the grams from the slicer and the
default price. Only what was really printed counts (`started_at` set).
"""
from __future__ import annotations

import json
import shutil
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from . import config
from .auth import current_user
from .db import get_app_settings, get_db, row, rows

router = APIRouter(prefix="/api", tags=["stats"])

ENDED = ("done", "failed", "cancelled")


def thumbs_dir():
    return config.DATA_DIR / "history"


def keep_thumb(job_id: int, slice_id: int) -> None:
    """Keep the preview image of a finished job (the slice folder is deleted after 48 h)."""
    src = config.SLICES_DIR / str(slice_id) / "thumb.png"
    if src.exists():
        d = thumbs_dir()
        d.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, d / f"{job_id}.png")


def _period(days: int) -> tuple[str, list]:
    if days and days > 0:
        return " AND j.finished_at >= datetime('now', ?)", [f"-{int(days)} days"]
    return "", []


def _job_rows(conn: sqlite3.Connection, where: str, args: list, limit: int | None = None) -> list[dict]:
    q = ("SELECT j.id, j.name, j.status, j.printer_id, j.user_id, j.started_at, j.finished_at, j.slice_id, j.error, "
         "s.file_id, s.result, p.name AS printer, COALESCE(NULLIF(u.display_name, ''), u.username) AS user, f.deleted_at AS file_deleted, "
         "(julianday(j.finished_at) - julianday(j.started_at)) * 86400 AS seconds "
         "FROM jobs j JOIN slices s ON s.id = j.slice_id "
         "LEFT JOIN printers p ON p.id = j.printer_id LEFT JOIN users u ON u.id = j.user_id "
         "LEFT JOIN files f ON f.id = s.file_id "
         f"WHERE j.status IN {ENDED} AND j.started_at IS NOT NULL" + where +
         " ORDER BY j.finished_at DESC, j.id DESC")
    if limit:
        q += f" LIMIT {int(limit)}"
    return rows(conn.execute(q, args))


def _usage(conn: sqlite3.Connection, job_ids: list[int]) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {}
    for i in range(0, len(job_ids), 500):
        part = job_ids[i:i + 500]
        q = f"SELECT * FROM spool_usage WHERE job_id IN ({','.join('?' * len(part))}) ORDER BY id"
        for u in rows(conn.execute(q, part)):
            out.setdefault(u["job_id"], []).append(u)
    return out


def _fallback_usage(j: dict, per_kg: float) -> list[dict]:
    """Job without usage rows (older than the spools): grams from the slicer, only for finished prints."""
    if j["status"] != "done":
        return []
    res = json.loads(j["result"] or "{}")
    types = res.get("filament_types") or []
    colours = res.get("filament_colours") or []
    out = []
    for i, g in enumerate(res.get("grams") or []):
        if not g:
            continue
        out.append({"spool_id": None, "filament": i, "material": types[i] if i < len(types) else None,
                    "color": colours[i] if i < len(colours) else None, "grams": round(float(g), 2),
                    "cost": round(float(g) * per_kg / 1000, 3), "estimated": True})
    return out


def _public(j: dict, usage: list[dict]) -> dict:
    thumb = None
    if (thumbs_dir() / f"{j['id']}.png").exists():
        thumb = f"/api/history/{j['id']}/thumb.png"
    elif (config.SLICES_DIR / str(j["slice_id"]) / "thumb.png").exists():
        thumb = f"/api/slices/{j['slice_id']}/thumbnail.png"
    elif j["file_id"] and not j["file_deleted"]:
        thumb = f"/api/files/{j['file_id']}/thumb.png"
    res = json.loads(j["result"] or "{}")
    return {
        "id": j["id"], "name": j["name"], "status": j["status"], "printer_id": j["printer_id"],
        "printer": j["printer"], "user": j["user"], "started_at": j["started_at"], "finished_at": j["finished_at"],
        "seconds": round(j["seconds"]) if j["seconds"] and j["seconds"] > 0 else None,
        "planned_seconds": res.get("seconds"), "file_id": None if j["file_deleted"] else j["file_id"],
        "slice_id": j["slice_id"],
        "grams": round(sum(u["grams"] or 0 for u in usage), 1),
        "cost": round(sum(u["cost"] or 0 for u in usage), 2),
        "estimated": any(u.get("estimated") for u in usage),
        "filaments": [{"material": u["material"], "color": u["color"], "grams": u["grams"], "cost": u["cost"],
                       "spool_id": u["spool_id"]} for u in usage],
        "error": json.loads(j["error"]) if j["error"] else None,
        "thumbnail": thumb,
    }


def _collect(conn, where: str, args: list, limit: int | None = None) -> list[dict]:
    per_kg = get_app_settings(conn).get("price_per_kg") or 0
    jobs = _job_rows(conn, where, args, limit)
    usage = _usage(conn, [j["id"] for j in jobs])
    return [_public(j, usage.get(j["id"]) or _fallback_usage(j, per_kg)) for j in jobs]


@router.get("/history")
def history(printer_id: int | None = None, before: int | None = None, limit: int = 30,
            user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Finished prints, newest first. Page on with `before` (id of the last entry)."""
    where, args = "", []
    if printer_id:
        where += " AND j.printer_id = ?"
        args.append(printer_id)
    if before:
        b = row(conn.execute("SELECT finished_at FROM jobs WHERE id = ?", (before,)))
        if b:
            where += " AND (j.finished_at < ? OR (j.finished_at = ? AND j.id < ?))"
            args += [b["finished_at"], b["finished_at"], before]
    limit = max(1, min(int(limit), 100))
    items = _collect(conn, where, args, limit + 1)
    return {"items": items[:limit], "more": len(items) > limit,
            "currency": get_app_settings(conn).get("currency") or "EUR"}


@router.get("/history/{job_id}/thumb.png")
def history_thumb(job_id: int, user: dict = Depends(current_user)):
    p = thumbs_dir() / f"{int(job_id)}.png"
    if not p.exists():
        raise HTTPException(404, {"code": "no_thumbnail"})
    return FileResponse(p, media_type="image/png")


@router.get("/stats")
def stats(days: int = 30, printer_id: int | None = None, user: dict = Depends(current_user),
          conn: sqlite3.Connection = Depends(get_db)):
    """Summary for a period (`days` = 0: everything)."""
    where, args = _period(days)
    if printer_id:
        where += " AND j.printer_id = ?"
        args.append(printer_id)
    items = _collect(conn, where, args)
    totals = {"prints": len(items), "done": 0, "failed": 0, "cancelled": 0, "seconds": 0, "grams": 0.0,
              "cost": 0.0}
    printers: dict[int, dict] = {}
    materials: dict[str, dict] = {}
    months: dict[str, dict] = {}
    top: dict[str, dict] = {}
    for it in items:
        totals[it["status"]] += 1
        totals["seconds"] += it["seconds"] or 0
        totals["grams"] += it["grams"]
        totals["cost"] += it["cost"]
        p = printers.setdefault(it["printer_id"], {"printer_id": it["printer_id"], "name": it["printer"],
                                                   "prints": 0, "done": 0, "seconds": 0, "grams": 0.0,
                                                   "cost": 0.0})
        p["prints"] += 1
        p["done"] += it["status"] == "done"
        p["seconds"] += it["seconds"] or 0
        p["grams"] += it["grams"]
        p["cost"] += it["cost"]
        for f in it["filaments"]:
            key = (f["material"] or "?").upper()
            m = materials.setdefault(key, {"material": key, "grams": 0.0, "cost": 0.0, "colors": {}})
            m["grams"] += f["grams"] or 0
            m["cost"] += f["cost"] or 0
            if f["color"]:
                c = f["color"].upper()[:7]
                m["colors"][c] = m["colors"].get(c, 0) + (f["grams"] or 0)
        mon = (it["finished_at"] or "")[:7]
        if mon:
            mm = months.setdefault(mon, {"month": mon, "prints": 0, "grams": 0.0, "cost": 0.0, "seconds": 0})
            mm["prints"] += 1
            mm["grams"] += it["grams"]
            mm["cost"] += it["cost"]
            mm["seconds"] += it["seconds"] or 0
        t = top.setdefault(it["name"], {"name": it["name"], "prints": 0, "file_id": it["file_id"]})
        t["prints"] += 1

    def rnd(d: dict) -> dict:
        return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in d.items()}

    ended = totals["done"] + totals["failed"]
    mats = sorted(materials.values(), key=lambda m: -m["grams"])
    for m in mats:
        m["colors"] = [{"color": c, "grams": round(g, 1)}
                       for c, g in sorted(m["colors"].items(), key=lambda x: -x[1])[:6]]
    return {
        "days": days, "currency": get_app_settings(conn).get("currency") or "EUR",
        "totals": rnd(totals) | {"success_rate": round(totals["done"] / ended, 3) if ended else None},
        "printers": [rnd(p) for p in sorted(printers.values(), key=lambda p: -p["prints"])],
        "materials": [rnd(m) for m in mats],
        "months": [rnd(m) for m in sorted(months.values(), key=lambda m: m["month"])],
        "top": sorted(top.values(), key=lambda t: -t["prints"])[:5],
        "estimated": any(it["estimated"] for it in items),
    }


@router.get("/slices/{sid}/cost")
async def slice_cost(sid: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Estimated filament cost of a slice result: price of the spool in the mapped slot, otherwise the default price."""
    from .printing import _get_slice

    return await estimate(conn, _get_slice(conn, sid, user))


async def estimate(conn, s: dict) -> dict:
    """Cost and spools running low for a slice row (also used before starting on its own)."""
    from . import spools
    from .printers.manager import manager

    settings = get_app_settings(conn)
    res = json.loads(s["result"] or "{}")
    params = json.loads(s["params"] or "{}")
    mapping = params.get("mapping") or [0]
    per_kg = settings.get("price_per_kg") or 0
    by_id: dict = {}
    if settings.get("spoolman_url"):
        try:
            by_id = {x["id"]: x for x in await spools.all_spools()}
        except spools.SpoolmanError:
            by_id = {}
    adapter = manager.adapters.get(s["printer_id"])
    tools = {t["index"]: t for t in ((adapter.state if adapter else {}) or {}).get("tools") or []}
    links = manager.spool_links.get(s["printer_id"]) or {}
    parts, total = [], 0.0
    for i, g in enumerate(res.get("grams") or []):
        if not g:
            continue
        tool = mapping[i] if i < len(mapping) else None
        sid_ = (tools.get(tool) or {}).get("spool_id") or links.get(tool) if tool is not None else None
        spool = by_id.get(int(sid_)) if sid_ else None
        cost = float(g) * spools.price_per_gram(spool, per_kg)
        total += cost
        parts.append({"filament": i, "grams": round(float(g), 2), "cost": round(cost, 2),
                      "spool_id": spool["id"] if spool else None,
                      "slot": (tools.get(tool) or {}).get("label") if tool is not None else None,
                      "left": spool.get("remaining_weight") if spool else None})
    need: dict[int, float] = {}
    left: dict[int, float] = {}
    slot: dict[int, str | None] = {}
    for f in parts:
        if f["spool_id"] and f["left"] is not None:
            need[f["spool_id"]] = need.get(f["spool_id"], 0) + f["grams"]
            left[f["spool_id"]] = f["left"]
            slot.setdefault(f["spool_id"], f["slot"])
    # only a warning: the print still starts, printers pause on their own when a spool runs out
    short = [{"spool_id": k, "need": round(v, 1), "left": round(left[k], 1), "missing": round(v - left[k], 1),
              "slot": slot[k]} for k, v in need.items() if v > left[k]]
    return {"cost": round(total, 2), "currency": settings.get("currency") or "EUR", "filaments": parts,
            "short": short}
