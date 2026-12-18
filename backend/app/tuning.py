"""Put tuned filament values into the slot's own filament profile (calibration, later the "print failed" help).

Never anything at the printer or in Spoolman: the values go into an own profile ("PLA Basic · kalibriert (U1 T2)")
that inherits from what the slot uses now, and the slot points to it (printers/slots.py, like setting it by hand).
A slot that already uses such a profile gets it updated instead of a new one.
"""

from __future__ import annotations

import json
import re

from fastapi import HTTPException

from . import userprofiles
from .db import row, rows, transaction
from .engine import slicer
from .printers import slots
from .printers.manager import load_row, manager


def slot_label(tool: dict) -> str:
    label = str(tool.get("label") or tool.get("index", 0) + 1)
    if label == "ext":
        return "Ext"
    return f"T{label}" if label.isdigit() else label


def short_name(name: str) -> str:
    """ "Snapmaker PLA Basic @U1" → "Snapmaker PLA Basic"."""
    return re.sub(r"\s*@.*$", "", name or "").strip() or name


def _tool(printer_id: int, index: int) -> tuple[dict, dict, dict]:
    """→ (printer row, tool as shown, tool as reported). 404 if the printer or slot is unknown."""
    a = manager.adapters.get(printer_id)
    if not a:
        raise HTTPException(404, {"code": "printer_not_found"})
    shown = next((t for t in a.state.get("tools") or [] if t.get("index") == index), None)
    reported = next((t for t in a.reported_tools or [] if t.get("index") == index), None) or shown
    if not shown:
        raise HTTPException(404, {"code": "tool_not_found"})
    return a, shown, reported


def slot_profile(conn, printer_id: int, index: int) -> dict:
    """What the slot prints with now: {"ref": {"id"…} | {"name"…}, "name", "own", "flat", "tool", "material"}."""
    from . import printing  # late: printing imports a lot

    prow = load_row(conn, printer_id)
    if not prow:
        raise HTTPException(404, {"code": "printer_not_found"})
    a, tool, _ = _tool(printer_id, index)
    ref = tool.get("profile") or None
    try:
        if ref and ref.get("id"):
            flat, info = userprofiles.resolve(conn, int(ref["id"]), "filament", prow["model"])
            out = {"ref": {"id": info["id"], "name": info["name"]}, "name": info["name"], "own": True}
        else:
            name = printing.filament_profiles(prow["model"], a.state.get("tools") or [], [index], [{}])[0]
            flat = slicer.library().flat("filament", name)
            out = {"ref": {"name": name}, "name": name, "own": False}
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 – profiles missing (engine not installed)
        raise HTTPException(503, {"code": "profile_missing", "detail": str(e)}) from None
    material = str(tool.get("type") or userprofiles.first_value(flat.get("filament_type")) or "PLA").upper()
    return {**out, "flat": flat, "tool": tool, "material": material, "printer": prow}


def values_of(flat: dict, keys) -> dict:
    """Profile values as the editor shows them (catalog.field_value), for "old → new"."""
    from .engine import catalog

    out = {}
    for k in keys:
        f = userprofiles.FIELDS_BY_KEY["filament"].get(k)
        if f:
            out[k] = catalog.field_value(f, flat.get(k))
    return out


def _calibrated_ids(conn) -> set[int]:
    """Own profiles made here (calibration or "print failed" help): these are updated instead of copied."""
    return {
        r[0]
        for r in conn.execute(
            "SELECT profile_id FROM calibrations WHERE profile_id IS NOT NULL "
            "UNION SELECT profile_id FROM print_feedback WHERE profile_id IS NOT NULL"
        )
    }


def _unique_name(conn, name: str, user_id: int) -> str:
    base, n = name[:110], 2
    out = base
    while conn.execute(
        "SELECT 1 FROM user_profiles WHERE kind = 'filament' AND name = ? AND user_id = ?", (out, user_id)
    ).fetchone():
        out = f"{base} {n}"
        n += 1
    return out


async def apply_filament(
    conn, user: dict, printer_id: int, index: int, values: dict, suffix: str = "kalibriert"
) -> dict:
    """Write values ({Orca key: value}, as the profile editor takes them) into the slot's own tuned profile and
    point the slot to it. → {"profile_id", "name", "created", "old", "new"}."""
    from .printers import api as printers_api  # late: the router pulls in the adapters

    cur = slot_profile(conn, printer_id, index)
    prow, tool = cur["printer"], cur["tool"]
    _, _, reported = _tool(printer_id, index)
    old = values_of(cur["flat"], values)
    tuned = _calibrated_ids(conn)
    target = None
    if cur["own"] and cur["ref"]["id"] in tuned:
        target = row(conn.execute("SELECT * FROM user_profiles WHERE id = ?", (cur["ref"]["id"],)))
    if not target:
        # a tuned profile of this slot made from the same base before (the slot entry was dropped on a spool change)
        for r in rows(
            conn.execute(
                "SELECT p.* FROM calibrations c JOIN user_profiles p ON p.id = c.profile_id "
                "WHERE c.printer_id = ? AND c.tool = ? AND p.inherits = ? AND p.user_id = ? ORDER BY c.id DESC",
                (printer_id, index, cur["name"], user["id"]),
            )
        ):
            target = r
            break
    created = False
    with transaction(conn):
        if target:
            data = userprofiles._write_values("filament", json.loads(target["data"] or "{}"), values)  # noqa: SLF001
            conn.execute(
                "UPDATE user_profiles SET data = ?, updated_at = ? WHERE id = ?",
                (json.dumps(data), userprofiles._now(), target["id"]),
            )  # noqa: SLF001
            pid, name = target["id"], target["name"]
        else:
            data = userprofiles._write_values("filament", {}, values)  # noqa: SLF001
            label = f"{short_name(cur['name'])} · {suffix} ({prow['name']} {slot_label(tool)})"
            name = _unique_name(conn, label, user["id"])
            c = conn.execute(
                "INSERT INTO user_profiles(user_id, kind, name, inherits, data) VALUES (?,?,?,?,?)",
                (user["id"], "filament", name, cur["name"], json.dumps(data)),
            )
            pid, created = c.lastrowid, True
    # the slot points to the profile (only in Plateful, nothing is written to the printer)
    settings = prow["settings"]
    entry = dict((settings.get("slots") or {}).get(str(index)) or {})
    if not entry:
        entry = {
            "type": str(tool.get("type") or cur["material"]).upper(),
            "color": "#" + str(tool.get("color") or "#FFFFFF").lstrip("#").upper()[:6],
            "sub_type": tool.get("sub_type") or None,
            "vendor": tool.get("vendor") or None,
            "fp": slots.fingerprint(reported),
        }
    entry["profile"] = {"id": pid, "name": name}
    settings.setdefault("slots", {})[str(index)] = entry
    await printers_api._save_slots(conn, printer_id, settings)  # noqa: SLF001
    return {
        "profile_id": pid,
        "name": name,
        "created": created,
        "old": old,
        "new": values_of(userprofiles.resolve(conn, pid, "filament", prow["model"])[0], values),
    }
