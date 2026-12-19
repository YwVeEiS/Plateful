"""Spools via Spoolman (self-hosted): list, remaining amount, price, usage.

- Plateful creates spools with a chip itself as soon as a printer reports them: U1 with an OpenRFID card (card UID),
  Bambu with RFID (`tray_uuid`). The id goes into the Spoolman field `card_uids`, so no spool is created
  twice. On the U1 Plateful links them with `SET_SPOOL_ID` (SpoolLink), after that Moonraker books itself.
- Spools without a chip are assigned to a tool in Plateful.
- Plateful books the usage of the Bambus at the end of a job (grams from slicing, proportional on cancel).
- Every job leaves its usage in `spool_usage` (statistics, costs), also on the U1.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import db, hooks, net
from .auth import current_user
from .db import get_app_settings, get_db, row, rows
from .live import hub
from .printers.manager import manager

log = logging.getLogger("plateful.spools")
router = APIRouter(prefix="/api/spools", tags=["spools"])

TIMEOUT = 8.0
CACHE_SECS = 30
VENDORS = {"Bambu": "Bambu Lab", "AC": "Anycubic", "Snapmaker": "Snapmaker", "SM": "Snapmaker"}
DENSITY = {
    "PLA": 1.24,
    "PETG": 1.27,
    "ABS": 1.04,
    "ASA": 1.07,
    "TPU": 1.21,
    "PC": 1.20,
    "PA": 1.14,
    "PET": 1.38,
    "PVA": 1.23,
    "HIPS": 1.04,
}
DEFAULT_WEIGHT = 1000.0


class SpoolmanError(Exception):
    def __init__(self, code: str, status: int = 502):
        super().__init__(code)
        self.code = code
        self.status = status


def _http(e: SpoolmanError) -> HTTPException:
    return HTTPException(e.status, {"code": e.code})


def spoolman_url(conn: sqlite3.Connection | None = None) -> str:
    own = conn is None
    conn = conn or db.connect()
    try:
        return (get_app_settings(conn).get("spoolman_url") or "").rstrip("/")
    finally:
        if own:
            conn.close()


class Spoolman:
    """Small client for the Spoolman API (v1)."""

    def __init__(self, base: str):
        if not base:
            raise SpoolmanError("spoolman_off", 409)
        self.base = base.rstrip("/") + "/api/v1"

    async def _req(self, method: str, path: str, **kw):
        try:
            r = await net.client().request(method, self.base + path, timeout=TIMEOUT, **kw)
        except httpx.HTTPError:
            raise SpoolmanError("spoolman_unreachable") from None
        if r.status_code == 404:
            raise SpoolmanError("spool_not_found", 404)
        if r.status_code >= 400:
            log.warning("Spoolman %s %s: %s %s", method, path, r.status_code, r.text[:300])
            raise SpoolmanError("spoolman_error")
        return r.json() if r.content else None

    async def spools(self, archived: bool = True) -> list[dict]:
        return await self._req("GET", "/spool", params={"allow_archived": str(archived).lower()})

    async def vendors(self) -> list[dict]:
        return await self._req("GET", "/vendor")

    async def filaments(self) -> list[dict]:
        return await self._req("GET", "/filament")

    async def create(self, kind: str, data: dict) -> dict:
        return await self._req("POST", f"/{kind}", json=data)

    async def patch(self, kind: str, oid: int, data: dict) -> dict:
        return await self._req("PATCH", f"/{kind}/{int(oid)}", json=data)

    async def use(self, spool_id: int, grams: float) -> dict:
        return await self._req("PUT", f"/spool/{int(spool_id)}/use", json={"use_weight": round(grams, 2)})

    async def currency(self) -> str | None:
        try:
            v = (await self._req("GET", "/setting/currency")).get("value")
            return json.loads(v) if v else None
        except (SpoolmanError, ValueError, AttributeError):
            return None


# --- Read spools -------------------------------------------------------------------------

_cache: dict = {"at": 0.0, "base": "", "spools": []}
_lock = asyncio.Lock()


async def all_spools(force: bool = False) -> list[dict]:
    base = spoolman_url()
    if not force and _cache["base"] == base and time.monotonic() - _cache["at"] < CACHE_SECS:
        return _cache["spools"]
    spools = await Spoolman(base).spools()
    _cache.update(at=time.monotonic(), base=base, spools=spools)
    return spools


def _forget() -> None:
    _cache["at"] = 0.0


def card_uids(spool: dict) -> set[str]:
    """Ids from the Spoolman field `card_uids` (JSON text, several separated by commas)."""
    raw = (spool.get("extra") or {}).get("card_uids") or ""
    try:
        raw = json.loads(raw)
    except (TypeError, ValueError):
        pass
    return {u.strip().upper() for u in str(raw or "").replace(";", ",").split(",") if u.strip()}


def by_uid(spools: list[dict], uid: str) -> dict | None:
    uid = uid.strip().upper()
    for s in spools:
        if not s.get("archived") and uid in card_uids(s):
            return s
    return None


def price_per_gram(spool: dict | None, fallback_per_kg: float) -> float:
    """Price per gram: price of the spool, otherwise of the filament, otherwise the default price."""
    if spool:
        if spool.get("price") and (spool.get("initial_weight") or 0) > 0:
            return spool["price"] / spool["initial_weight"]
        f = spool.get("filament") or {}
        if f.get("price") and (f.get("weight") or 0) > 0:
            return f["price"] / f["weight"]
    return (fallback_per_kg or 0) / 1000


def public_spool(s: dict, meta: dict | None = None) -> dict:
    f = s.get("filament") or {}
    init = s.get("initial_weight") or f.get("weight") or None
    rest = s.get("remaining_weight")
    return {
        "id": s["id"],
        "name": f.get("name") or "",
        "vendor": (f.get("vendor") or {}).get("name") or "",
        "material": f.get("material") or "",
        "color": f"#{f['color_hex'][:6].upper()}" if f.get("color_hex") else None,
        "colors": [f"#{c[:6].upper()}" for c in (f.get("multi_color_hexes") or "").split(",") if c],
        "initial_weight": init,
        "remaining_weight": round(rest, 1) if rest is not None else None,
        "used_weight": round(s.get("used_weight") or 0, 1),
        "percent": round(100 * rest / init) if rest is not None and init else None,
        "price": s.get("price") if s.get("price") is not None else f.get("price"),
        "price_own": s.get("price") is not None,
        "location": s.get("location") or "",
        "comment": s.get("comment") or "",
        "archived": bool(s.get("archived")),
        "first_used": s.get("first_used"),
        "last_used": s.get("last_used"),
        "registered": s.get("registered"),
        "chip": bool(card_uids(s)),
        "auto": bool(meta and meta.get("auto")),
        "needs_check": bool(meta and meta.get("auto") and not meta.get("checked_at")),
    }


def _meta(conn) -> dict[int, dict]:
    return {r["spool_id"]: r for r in rows(conn.execute("SELECT * FROM spool_meta"))}


def loaded_where() -> dict[int, list[dict]]:
    """Which spool is in which printer (tool) right now?"""
    out: dict[int, list[dict]] = {}
    for p in manager.all_public():
        for t in (p.get("state") or {}).get("tools") or []:
            sid = t.get("spool_id")
            if sid and not t.get("empty"):
                out.setdefault(int(sid), []).append(
                    {
                        "printer_id": p["id"],
                        "printer": p["name"],
                        "tool": t["index"],
                        "label": t.get("label"),
                        "card": bool(t.get("card_uid") or t.get("uuid")),
                    }
                )
    for places in out.values():
        # A spool sits in one place only. If a printer reports it more than once (old assignment in the U1),
        # the slot that reads its chip wins.
        for pid in {x["printer_id"] for x in places}:
            mine = [x for x in places if x["printer_id"] == pid]
            if len(mine) > 1 and any(x["card"] for x in mine):
                places[:] = [x for x in places if x["printer_id"] != pid or x["card"]]
        for x in places:
            x.pop("card", None)
    return out


# --- Create and link automatically -----------------------------------------------------


def _hex(color: str | None) -> str | None:
    c = (color or "").lstrip("#").upper()
    return c[:6] if len(c) >= 6 else None


async def _ensure_filament(
    sm: Spoolman, vendor: str, material: str, name: str, color: str | None, weight: float
) -> dict:
    vendors = await sm.vendors()
    v = next((x for x in vendors if x["name"].lower() == vendor.lower()), None)
    if not v:
        v = await sm.create("vendor", {"name": vendor})
    for f in await sm.filaments():
        if (
            (f.get("vendor") or {}).get("id") == v["id"]
            and (f.get("material") or "") == material
            and (f.get("name") or "") == name
            and (f.get("color_hex") or "").upper() == (color or "")
        ):
            return f
    data = {
        "name": name,
        "vendor_id": v["id"],
        "material": material,
        "density": DENSITY.get(material.upper(), 1.24),
        "diameter": 1.75,
        "weight": weight,
    }
    if color:
        data["color_hex"] = color
    return await sm.create("filament", data)


async def create_for_tool(sm: Spoolman, tool: dict, uid: str, rfid_vendor: str | None = None) -> dict:
    """Create a spool for a recognised tool (chip id in card_uids). rfid_vendor: capability of the printer,
    the vendor of chip spools when the chip doesn't name one."""
    material = (tool.get("type") or "PLA").upper()
    sub = (tool.get("sub_type") or "").strip()
    vendor = tool.get("vendor") or rfid_vendor or "Unbekannt"
    vendor = VENDORS.get(vendor, vendor)
    name = sub if sub and material.lower() in sub.lower() else f"{material} {sub}".strip()
    weight = float(tool.get("weight") or DEFAULT_WEIGHT)
    fil = await _ensure_filament(sm, vendor, material, name, _hex(tool.get("color")), weight)
    data = {
        "filament_id": fil["id"],
        "initial_weight": weight,
        "extra": {"card_uids": json.dumps(uid)},
        "comment": "created by Plateful",
    }
    if isinstance(tool.get("remain"), int) and 0 <= tool["remain"] <= 100:
        data["remaining_weight"] = round(weight * tool["remain"] / 100, 1)
    spool = await sm.create("spool", data)
    conn = db.connect()
    try:
        # Bambu reports the remaining amount itself (AMS), then nobody needs to check
        checked = "datetime('now')" if "remaining_weight" in data else "NULL"
        conn.execute(
            f"INSERT OR REPLACE INTO spool_meta(spool_id, auto, checked_at) VALUES (?, 1, {checked})", (spool["id"],)
        )
        conn.commit()
    finally:
        conn.close()
    log.info("Spool %s created (%s %s, id %s)", spool["id"], vendor, name, uid)
    return spool


def _fingerprint(tool: dict) -> str:
    return f"{(tool.get('type') or '').upper()}|{(tool.get('color') or '').upper()}"


async def sync_printer(printer_id: int, tools: list[dict]) -> None:
    """Recognise the tools' spools, create missing ones, link U1 channels, remember the assignment."""
    base = spoolman_url()
    row_ = manager.rows.get(printer_id)
    if not base or not row_:
        manager.spool_links.pop(printer_id, None)
        return
    caps = manager.capabilities(printer_id)
    sm = Spoolman(base)
    async with _lock:
        spools = await all_spools()
        links: dict[int, int] = {}
        manual = (row_.get("settings") or {}).get("spools") or {}
        for t in tools:
            if t.get("empty"):
                continue
            idx = t["index"]
            uid = (t.get("card_uid") or t.get("uuid") or "").strip().upper()
            if uid:
                s = by_uid(spools, uid)
                if not s:
                    s = await create_for_tool(sm, t, uid, caps["rfid_vendor"])
                    spools = await all_spools(force=True)
                if caps["spool_link"] and t.get("spool_id") != s["id"]:
                    try:
                        await manager.adapters[printer_id].link_spool(idx, s["id"])
                    except Exception as e:  # noqa: BLE001 – adapter call (any connection error): link next sync
                        log.warning("SET_SPOOL_ID %s/%s: %s", printer_id, idx, e)
                links[idx] = s["id"]
                continue
            if t.get("spool_id"):
                continue  # U1: linked by hand at the printer
            m = manual.get(str(idx))
            if m and m.get("fp") == _fingerprint(t):
                links[idx] = int(m["id"])
        manager.spool_links[printer_id] = links


async def on_tools(printer_id: int, tools: list[dict]) -> None:
    try:
        await sync_printer(printer_id, tools)
    except SpoolmanError as e:
        if e.code != "spoolman_off":
            log.warning("Syncing spools (%s): %s", printer_id, e.code)
        return
    await manager._send(printer_id)
    await hub.broadcast({"type": "spools"})  # "In the printer" has changed


manager.tool_listeners.append(on_tools)


async def sync_loop() -> None:
    """Sync regularly (new Spoolman spools, changed settings)."""
    await asyncio.sleep(5)
    while True:
        for pid, a in list(manager.adapters.items()):
            await on_tools(pid, (a.state or {}).get("tools") or [])
        await asyncio.sleep(300)


# --- Usage per job ---------------------------------------------------------------------


async def record_job(job_id: int, fraction: float) -> None:
    """Record the usage of a finished job; for the Bambus also book it in Spoolman."""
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
        settings = get_app_settings(conn)
    finally:
        conn.close()
    result = json.loads(j["result"] or "{}")
    mapping = json.loads(j["mapping"] or "[]")
    grams = result.get("grams") or []
    colors = result.get("colors") or (json.loads(j["params"] or "{}").get("colors") or [])
    pid = j["printer_id"]
    plateful_books = manager.capabilities(pid)["plateful_books_usage"]  # else the printer (or nobody) books
    adapter = manager.adapters.get(pid)
    tools = {t["index"]: t for t in ((adapter.state if adapter else {}) or {}).get("tools") or []}
    links = manager.spool_links.get(pid) or {}
    spools = {}
    base = settings.get("spoolman_url") or ""
    if base:
        try:
            spools = {s["id"]: s for s in await all_spools(force=True)}
        except SpoolmanError:
            spools = {}
    entries = []
    for i, g in enumerate(grams):
        tool = mapping[i] if i < len(mapping) else (0 if i == 0 else -1)
        if tool is None or tool < 0 or not g:
            continue
        used = round(float(g) * fraction, 2)
        if used <= 0:
            continue
        t = tools.get(tool) or {}
        sid = t.get("spool_id") or links.get(tool)
        spool = spools.get(int(sid)) if sid else None
        cost = round(used * price_per_gram(spool, settings.get("price_per_kg") or 0), 3)
        material = ((spool or {}).get("filament") or {}).get("material") or t.get("type")
        color = public_spool(spool)["color"] if spool else (colors[i] if i < len(colors) else t.get("color"))
        entries.append(
            {
                "spool_id": int(sid) if sid else None,
                "tool": tool,
                "filament": i,
                "material": material,
                "color": color,
                "grams": used,
                "cost": cost,
            }
        )
    booked_ids = set()
    if plateful_books and base:
        sm = Spoolman(base)
        for e in entries:
            if e["spool_id"]:
                try:
                    await sm.use(e["spool_id"], e["grams"])
                    booked_ids.add(id(e))
                except SpoolmanError as err:
                    log.warning("Booking usage (spool %s): %s", e["spool_id"], err.code)
        _forget()
    conn = db.connect()
    try:
        for e in entries:
            conn.execute(
                "INSERT INTO spool_usage(job_id, printer_id, spool_id, tool, filament, material, color, "
                "grams, cost, booked) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    job_id,
                    pid,
                    e["spool_id"],
                    e["tool"],
                    e["filament"],
                    e["material"],
                    e["color"],
                    e["grams"],
                    e["cost"],
                    1 if id(e) in booked_ids or not plateful_books else 0,
                ),
            )
        conn.commit()
    finally:
        conn.close()
    if entries:
        await hub.broadcast({"type": "spools"})


# --- API ------------------------------------------------------------------------------------


@router.get("")
async def list_spools(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    settings = get_app_settings(conn)
    if not settings.get("spoolman_url"):
        return {"configured": False, "spools": [], "currency": settings.get("currency")}
    try:
        spools = await all_spools(force=True)
    except SpoolmanError as e:
        return {
            "configured": True,
            "reachable": False,
            "error": e.code,
            "spools": [],
            "currency": settings.get("currency"),
        }
    meta = _meta(conn)
    where = loaded_where()
    out = []
    for s in spools:
        p = public_spool(s, meta.get(s["id"]))
        p["loaded"] = where.get(s["id"], [])
        out.append(p)
    currency = await Spoolman(settings["spoolman_url"]).currency() or settings.get("currency")
    return {
        "configured": True,
        "reachable": True,
        "spools": out,
        "currency": currency,
        "spoolman_url": settings["spoolman_url"],
        "price_per_kg": settings.get("price_per_kg"),
    }


class SpoolPatch(BaseModel):
    remaining_weight: float | None = Field(default=None, ge=0, le=100000)
    initial_weight: float | None = Field(default=None, gt=0, le=100000)
    price: float | None = Field(default=None, ge=0, le=100000)
    location: str | None = Field(default=None, max_length=64)
    comment: str | None = Field(default=None, max_length=1024)
    archived: bool | None = None


@router.patch("/{spool_id}")
async def patch_spool(
    spool_id: int, body: SpoolPatch, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    data = body.model_dump(exclude_none=True)
    try:
        s = await Spoolman(spoolman_url(conn)).patch("spool", spool_id, data)
    except SpoolmanError as e:
        raise _http(e) from None
    if "remaining_weight" in data:
        conn.execute(
            "INSERT INTO spool_meta(spool_id, auto, checked_at) VALUES (?, 0, datetime('now')) "
            "ON CONFLICT(spool_id) DO UPDATE SET checked_at = datetime('now')",
            (spool_id,),
        )
    _forget()
    await hub.broadcast({"type": "spools"})
    p = public_spool(s, _meta(conn).get(spool_id))
    p["loaded"] = loaded_where().get(spool_id, [])
    return p


class SpoolIn(BaseModel):
    vendor: str = Field(min_length=1, max_length=64)
    material: str = Field(min_length=1, max_length=32)
    name: str = Field(default="", max_length=64)
    color: str | None = Field(default=None, pattern=r"^#?[0-9A-Fa-f]{6}$")
    weight: float = Field(default=DEFAULT_WEIGHT, gt=0, le=100000)
    remaining_weight: float | None = Field(default=None, ge=0, le=100000)
    price: float | None = Field(default=None, ge=0, le=100000)
    location: str = Field(default="", max_length=64)


@router.post("", status_code=201)
async def create_spool(body: SpoolIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    try:
        sm = Spoolman(spoolman_url(conn))
        material = body.material.strip().upper()
        fil = await _ensure_filament(
            sm, body.vendor.strip(), material, body.name.strip() or material, _hex(body.color), body.weight
        )
        data = {"filament_id": fil["id"], "initial_weight": body.weight}
        for k in ("remaining_weight", "price"):
            if getattr(body, k) is not None:
                data[k] = getattr(body, k)
        if body.location.strip():
            data["location"] = body.location.strip()
        s = await sm.create("spool", data)
    except SpoolmanError as e:
        raise _http(e) from None
    conn.execute(
        "INSERT OR REPLACE INTO spool_meta(spool_id, auto, checked_at) VALUES (?, 0, datetime('now'))", (s["id"],)
    )
    _forget()
    await hub.broadcast({"type": "spools"})
    return public_spool(s)


class AssignIn(BaseModel):
    printer_id: int
    tool: int = Field(ge=0, le=255)
    spool_id: int | None = Field(default=None, ge=1)


@router.put("/assign")
async def assign_spool(body: AssignIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Assign a spool without a chip to a tool (or unassign it). U1: SpoolLink, Bambu: remembered in Plateful
    until another spool (type/colour) is in the slot."""
    a = manager.adapters.get(body.printer_id)
    r = manager.rows.get(body.printer_id)
    if not a or not r:
        raise HTTPException(404, {"code": "printer_not_found"})
    tool = next((t for t in (a.state or {}).get("tools") or [] if t["index"] == body.tool), None)
    if not tool:
        raise HTTPException(404, {"code": "tool_not_found"})
    if manager.capabilities(body.printer_id)["spool_link"]:
        try:
            await a.link_spool(body.tool, body.spool_id)
        except Exception as e:  # noqa: BLE001 – adapter call: any connection error means the printer is not there
            log.warning("Link spool %s/%s: %s", body.printer_id, body.tool, e)
            raise HTTPException(502, {"code": "printer_offline"}) from None
    settings = dict(r.get("settings") or {})
    manual = dict(settings.get("spools") or {})
    if body.spool_id:
        manual[str(body.tool)] = {"id": body.spool_id, "fp": _fingerprint(tool)}
    else:
        manual.pop(str(body.tool), None)
    settings["spools"] = manual
    conn.execute("UPDATE printers SET settings = ? WHERE id = ?", (json.dumps(settings), body.printer_id))
    conn.commit()
    manager.update_settings(body.printer_id, settings)
    links = dict(manager.spool_links.get(body.printer_id) or {})
    if body.spool_id:
        links[body.tool] = body.spool_id
    else:
        links.pop(body.tool, None)
    manager.spool_links[body.printer_id] = links
    await manager._send(body.printer_id)
    await hub.broadcast({"type": "spools"})
    return {"ok": True}


async def _on_job_ended(job_id: int, slice_id: int, share: float) -> None:
    await record_job(job_id, share)


hooks.job_ended.append(_on_job_ended)
