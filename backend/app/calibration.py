"""Guided calibration (feature 3, K1, K2, K3): flow, pressure advance, temperature tower, retraction (length and
speed), max volumetric speed, overhangs and bridges, fit (clearance) and shrinkage for one tool/slot.

Flow: pick printer and slot → pick a test (`GET /tests`) → `POST /api/calibrations` writes the test plate
(engine/calib.py) as a file of kind 'calibration' (not in the library) → the web app slices it with
`POST /api/slices` (printing.create_slice takes the test's settings from here, `_run_slice` puts the commands
into the G-code) and prints it as usual → after the print: pick the best field/band (`/choice`) or type in what the
caliper says (`/measure`, shrinkage) → `/apply` puts the value into the slot's own filament profile (tuning.py).
Nothing goes to the printer or to Spoolman.

Fit is different: its result is no profile value but information per printer and material (`printer_fits`,
`GET /fits`). A model takes it as `xy_hole_compensation` only when the user asks for it on the print page
(`POST /api/files/{id}/fit` → files.prefs "next", like the "print failed" help).

Overhangs and bridges (K3) likewise: the steepest clean overhang and the longest clean bridge per printer and material
(`printer_limits`, `GET /limits`); the smart settings of the print page use them instead of the fixed limits.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import sqlite3
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import config, db, printing, push, tuning  # printing first: its job listener runs before ours
from .auth import current_user
from .db import get_db, row, rows, transaction
from .engine import calib, catalog, files3d, slicer
from .engine.profiles import first_value
from .printers.manager import load_row, manager

log = logging.getLogger("plateful.calibration")
router = APIRouter(prefix="/api/calibrations", tags=["calibration"])

# profile values the tests change (shown as "now" and as "old → new")
VALUE_KEYS = {
    "flow": ("filament_flow_ratio",),
    "pa": ("enable_pressure_advance", "pressure_advance"),
    "temp": ("nozzle_temperature", "nozzle_temperature_initial_layer"),
    "retract": ("filament_retraction_length",),
    "retract_speed": ("filament_retraction_speed",),
    "mvs": ("filament_max_volumetric_speed",),
    "overhang": (),
    "fit": (),
    "shrink": ("filament_shrink", "filament_shrinkage_compensation_z"),
}
# a value the filament profile leaves to the printer profile ("nil"): shown with the printer's value
MACHINE_FALLBACK = {"filament_retraction_length": "retraction_length", "filament_retraction_speed": "retraction_speed"}
NAMES = {
    "flow": "Kalibrierung Flow",
    "pa": "Kalibrierung Pressure Advance",
    "temp": "Kalibrierung Temperatur",
    "retract": "Kalibrierung Rückzug",
    "retract_speed": "Kalibrierung Rückzugsgeschwindigkeit",
    "mvs": "Kalibrierung Max. Volumenstrom",
    "fit": "Kalibrierung Passung",
    "overhang": "Kalibrierung Überhang und Brücke",
    "shrink": "Kalibrierung Schrumpfung",
}
ALL_KEYS = tuple(dict.fromkeys(k for ks in VALUE_KEYS.values() for k in ks))
ACTIVE_JOB = ("queued", "sending", "printing", "uploaded")


def _now() -> str:
    from .auth import iso, now_utc

    return iso(now_utc())


def _machine(model_id: str) -> tuple[dict, dict]:
    m = catalog.model(model_id)
    flat = m.get("machine_flat") or slicer.library().flat("machine", m["machine"], m["vendor"])
    return m, flat


def values(flat: dict, machine: dict) -> dict:
    """The profile's values of all tests; retraction from the printer profile if the filament has none."""
    out = tuning.values_of(flat, ALL_KEYS)
    for k, mk in MACHINE_FALLBACK.items():
        if out.get(k) is None:
            v = calib._num(machine.get(mk), -1)  # noqa: SLF001
            out[k] = round(v, 3) if v >= 0 else None
    return out


def public(r: dict) -> dict:
    params = json.loads(r["params"] or "{}")
    base = json.loads(r["base_profile"] or "{}")
    return {
        "id": r["id"],
        "printer_id": r["printer_id"],
        "tool": r["tool"],
        "kind": r["kind"],
        "material": r["material"],
        "params": params.get("test") or {},
        "layout": params.get("layout") or {},
        "flavor": params.get("flavor"),
        "experimental": bool(params.get("experimental")),
        "base": base,
        "file_id": r["file_id"],
        "slice_id": r["slice_id"],
        "job_id": r["job_id"],
        "status": r["status"],
        "choice": r["choice"],
        "value": r["value"],
        "profile_id": r["profile_id"],
        "result": params.get("result"),
        "applied": params.get("applied"),
        "picks": params.get("picks"),
        "measured": params.get("measured"),
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def _get(conn, cid: int, user: dict) -> dict:
    r = row(conn.execute("SELECT * FROM calibrations WHERE id = ?", (cid,)))
    if not r or (r["user_id"] != user["id"] and user["role"] != "admin"):
        raise HTTPException(404, {"code": "calibration_not_found"})
    return r


def refresh(conn, r: dict) -> tuple[dict, bool]:
    """Follow the slice and the print: sliced → printing → printed (a failed or cancelled print goes back to
    sliced, it can be printed again). → (row, whether it just became printed)."""
    if r["status"] not in ("prepared", "sliced", "printing") or not r["slice_id"]:
        return r, False
    s = row(conn.execute("SELECT status FROM slices WHERE id = ?", (r["slice_id"],)))
    j = row(conn.execute("SELECT id, status FROM jobs WHERE slice_id = ? ORDER BY id DESC LIMIT 1", (r["slice_id"],)))
    status, job_id = r["status"], r["job_id"]
    if j and j["status"] in ACTIVE_JOB:
        status, job_id = "printing", j["id"]
    elif j and j["status"] == "done":
        status, job_id = "printed", j["id"]
    elif s and s["status"] == "done":
        status = "sliced"
    elif r["status"] != "prepared":
        status = "prepared" if not s or s["status"] in ("failed", "cancelled") else r["status"]
    if (status, job_id) == (r["status"], r["job_id"]):
        return r, False
    with transaction(conn):
        conn.execute(
            "UPDATE calibrations SET status = ?, job_id = ?, updated_at = ? WHERE id = ?",
            (status, job_id, _now(), r["id"]),
        )
    return row(conn.execute("SELECT * FROM calibrations WHERE id = ?", (r["id"],))), status == "printed"


# --- Fit per printer and material (K2) -----------------------------------------------------------


def _fit_public(r: dict) -> dict:
    return {
        "printer_id": r["printer_id"],
        "material": r["material"],
        "clearance": r["clearance"],
        "calibration_id": r["calibration_id"],
        "updated_at": r["updated_at"],
    }


def _material_row(conn, table: str, printer_id: int, material: str | None) -> dict | None:
    """The row for the printer and the material: the exact material ("PETG HF"), otherwise its base material
    ("PETG")."""
    if not material:
        return None
    from .printers import slots  # late: printers pulls in httpx

    names = list(dict.fromkeys([str(material).upper(), str(slots.base_material(material)).upper()]))
    for n in names:
        r = row(conn.execute(f"SELECT * FROM {table} WHERE printer_id = ? AND material = ?", (printer_id, n)))  # noqa: S608
        if r:
            return r
    return None


def fit_for(conn, printer_id: int, material: str | None) -> dict | None:
    """The clearance measured for the printer and the material (or its base material)."""
    r = _material_row(conn, "printer_fits", printer_id, material)
    return _fit_public(r) if r else None


@router.get("/fits")
def list_fits(
    printer_id: int | None = None, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Measured clearances per printer and material (material advisor, learning path, print page)."""
    sql = "SELECT f.* FROM printer_fits f JOIN printers p ON p.id = f.printer_id"
    args: list = []
    if printer_id:
        sql += " WHERE f.printer_id = ?"
        args.append(printer_id)
    return {"fits": [_fit_public(r) for r in rows(conn.execute(sql + " ORDER BY f.printer_id, f.material", args))]}


class FitApplyIn(BaseModel):
    file_id: int
    printer_id: int
    material: str = Field(min_length=1, max_length=40)
    before: float | None = None  # the value the print page has now (shown as "before")


@router.post("/fits/apply")
def apply_fit_to_model(
    body: FitApplyIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """ "Use for this model": the measured clearance as xy_hole_compensation for the model's next print
    (files.prefs "next", shown and undone like the suggestion of the "print failed" help). Never automatic."""
    from . import troubleshoot

    f = printing._get_file(conn, body.file_id, user)  # noqa: SLF001
    if f["kind"] != "model":
        raise HTTPException(409, {"code": "file_gone"})
    fit = fit_for(conn, body.printer_id, body.material)
    if not fit:
        raise HTTPException(404, {"code": "fit_missing"})
    c = fit["clearance"]
    prefs = troubleshoot._file_prefs(conn, f["id"])  # noqa: SLF001
    nxt = troubleshoot._next_active(conn, f["id"], prefs) or {"basic": {}, "advanced": {}, "items": []}  # noqa: SLF001
    nxt.setdefault("advanced", {})["xy_hole_compensation"] = c
    items = [it for it in nxt.get("items") or [] if it.get("field") != "xy_hole_compensation"]
    items.append(
        {
            "id": f"fit:{fit['calibration_id'] or 0}",
            "problem": "fit",
            "field": "xy_hole_compensation",
            "before": body.before,
            "after": c,
            "unit": "mm",
        }
    )
    nxt.update(items=items, at=_now(), source=nxt.get("source") or f"fit:{body.printer_id}:{fit['material']}")
    prefs["next"] = nxt
    with transaction(conn):
        conn.execute("UPDATE files SET prefs = ? WHERE id = ?", (json.dumps(prefs), f["id"]))
    return {"next": nxt}


# --- Overhang and bridge limits per printer and material (K3) -----------------------------------------


def _limits_public(r: dict) -> dict:
    return {
        "printer_id": r["printer_id"],
        "material": r["material"],
        "overhang_angle": r["overhang_angle"],
        "bridge_length": r["bridge_length"],
        "calibration_id": r["calibration_id"],
        "updated_at": r["updated_at"],
    }


def limits_for(conn, printer_id: int, material: str | None) -> dict | None:
    """The overhang and bridge limits measured for the printer and the material (or its base material)."""
    r = _material_row(conn, "printer_limits", printer_id, material)
    return _limits_public(r) if r else None


@router.get("/limits")
def list_limits(
    printer_id: int | None = None,
    material: str | None = None,
    user: dict = Depends(current_user),
    conn: sqlite3.Connection = Depends(get_db),
):
    """Measured overhang and bridge limits per printer and material. With printer_id and material also "match": the
    limits the smart settings of the print page use for them (exact material, else its base material), or null."""
    sql = "SELECT l.* FROM printer_limits l JOIN printers p ON p.id = l.printer_id"
    args: list = []
    if printer_id:
        sql += " WHERE l.printer_id = ?"
        args.append(printer_id)
    out = [_limits_public(r) for r in rows(conn.execute(sql + " ORDER BY l.printer_id, l.material", args))]
    match = limits_for(conn, printer_id, material[:40]) if printer_id and material else None
    return {"limits": out, "match": match}


# --- Pressure advance set per slot (default of the X1's own flow dynamics calibration at the print start) ---


def pa_calibrated(flat: dict) -> bool:
    """Does the filament profile bring its own pressure advance (calibrated here or entered by hand)?"""
    v = first_value(flat.get("enable_pressure_advance"))
    return str(v).strip().lower() in ("1", "true")


@router.get("/pressure-advance")
def pressure_advance(printer_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """{"auto_flow": the printer measures it itself, "tools": {index: profile of the slot has a PA}}."""
    prow = load_row(conn, printer_id)
    if not prow:
        raise HTTPException(404, {"code": "printer_not_found"})
    a = manager.adapters.get(printer_id)
    out = {}
    for t in (a.state.get("tools") if a else None) or []:
        if t.get("index") is None or t.get("empty"):
            continue
        try:
            out[str(t["index"])] = pa_calibrated(tuning.slot_profile(conn, printer_id, t["index"])["flat"])
        except HTTPException:
            continue
    return {"auto_flow": catalog.auto_flow_dynamics(prow["model"]), "tools": out}


# --- Tests for a slot ----------------------------------------------------------------------------


@router.get("/tests")
def list_tests(
    printer_id: int, tool: int = 0, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """The slot (material, current profile and its values) and the tests that fit, in the recommended order."""
    cur = tuning.slot_profile(conn, printer_id, tool)
    prow = cur["printer"]
    try:
        m, machine = _machine(prow["model"])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, {"code": "profile_missing", "detail": str(e)}) from None
    fl = calib.flavor(m, machine)
    bowden = calib.is_bowden(machine)
    ctx = calib.context(machine)
    tests = []
    for kind in calib.ORDER:
        minutes, grams = calib.ESTIMATE[kind]
        tests.append(
            {
                "kind": kind,
                "available": calib.available(kind),
                "params": calib.default_params(kind, cur["material"], bowden, ctx),
                "minutes": minutes,
                "grams": grams,
                "optional": kind in calib.OPTIONAL,
                "measured": kind in calib.MEASURED,
                "experimental": kind == "pa" and fl not in ("klipper", "bambu"),
            }
        )
    recent = rows(
        conn.execute(
            "SELECT * FROM calibrations WHERE printer_id = ? AND tool = ? AND user_id = ? AND status != 'discarded' "
            "ORDER BY id DESC LIMIT 20",
            (printer_id, tool, user["id"]),
        )
    )
    done = {}
    for r in recent:
        done.setdefault(r["kind"], public(r))
    t = cur["tool"]
    return {
        "printer": {
            "id": prow["id"],
            "name": prow["name"],
            "model": prow["model"],
            "flavor": fl,
            "bambu": fl == "bambu",
            "auto_flow": catalog.auto_flow_dynamics(prow["model"]),
            "bowden": bowden,
        },
        "tool": {
            "index": t.get("index"),
            "label": tuning.slot_label(t),
            "type": t.get("type"),
            "color": t.get("color"),
            "empty": bool(t.get("empty")),
        },
        "material": cur["material"],
        "profile": {"name": cur["name"], "own": cur["own"]},
        "values": values(cur["flat"], machine),
        "tests": tests,
        "latest": done,
        "fit": fit_for(conn, prow["id"], cur["material"]),
        "overhang_limits": limits_for(conn, prow["id"], cur["material"]),
        "limits": {
            "retract_max": calib.RETRACT_MAX[bowden],
            "max_e": ctx["max_e"] or None,
            "mvs_max": calib.mvs_range(cur["material"], ctx["nozzle"])[2],
        },
    }


@router.get("")
def list_calibrations(
    printer_id: int | None = None, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """The account's calibrations, newest first (open ones are those not applied or discarded)."""
    sql = "SELECT * FROM calibrations WHERE user_id = ?"
    args: list = [user["id"]]
    if printer_id:
        sql += " AND printer_id = ?"
        args.append(printer_id)
    out = []
    for r in rows(conn.execute(sql + " ORDER BY id DESC LIMIT 50", args)):
        r, _ = refresh(conn, r)
        out.append(public(r))
    return {"calibrations": out}


class CalibIn(BaseModel):
    printer_id: int
    tool: int = Field(default=0, ge=0, le=300)
    kind: Literal["flow", "pa", "temp", "retract", "retract_speed", "mvs", "overhang", "fit", "shrink"]
    params: dict = Field(default_factory=dict)


@router.post("")
async def create_calibration(
    body: CalibIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Write the test plate for the slot (a file that stays out of the library) and remember the test."""
    cur = tuning.slot_profile(conn, body.printer_id, body.tool)
    if cur["tool"].get("empty"):
        raise HTTPException(409, {"code": "slot_empty"})
    if not calib.available(body.kind):
        raise HTTPException(404, {"code": "calib_model_missing"})
    prow = cur["printer"]
    try:
        m, machine = _machine(prow["model"])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, {"code": "profile_missing", "detail": str(e)}) from None
    fl = calib.flavor(m, machine)
    try:
        p = calib.clean_params(
            body.kind, body.params, cur["material"], calib.is_bowden(machine), calib.context(machine)
        )
    except calib.CalibError as e:
        raise HTTPException(400, {"code": str(e)}) from None
    p = calib.prepare(body.kind, p, machine, cur["flat"])
    config.FILES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = config.FILES_DIR / f".calib-{user['id']}-{body.kind}-{id(body)}.3mf"
    try:
        layout = await asyncio.to_thread(calib.build, body.kind, tmp, machine, p)
        analysis = await asyncio.to_thread(files3d.analyze, tmp, "calib.3mf")
        size = tmp.stat().st_size
    except (calib.CalibError, files3d.FileError, OSError) as e:
        tmp.unlink(missing_ok=True)
        raise HTTPException(500, {"code": "calib_build_failed", "detail": str(e)[:200]}) from None
    name = NAMES[body.kind] + f" {cur['material']}.3mf"
    base = {"ref": cur["ref"], "name": cur["name"], "own": cur["own"], "values": values(cur["flat"], machine)}
    params = {
        "test": p,
        "layout": layout,
        "flavor": fl,
        "experimental": body.kind == "pa" and fl not in ("klipper", "bambu"),
    }
    with transaction(conn):
        c = conn.execute(
            "INSERT INTO files(user_id, name, ext, size, sha256, analysis, kind) VALUES (?,?,?,?,?,?, 'calibration')",
            (user["id"], name, ".3mf", size, "", json.dumps(analysis)),
        )
        fid = c.lastrowid
        c = conn.execute(
            "INSERT INTO calibrations(user_id, printer_id, tool, kind, material, base_profile, params, "
            "file_id) VALUES (?,?,?,?,?,?,?,?)",
            (user["id"], prow["id"], body.tool, body.kind, cur["material"], json.dumps(base), json.dumps(params), fid),
        )
        cid = c.lastrowid
    d = config.FILES_DIR / str(fid)
    d.mkdir(parents=True, exist_ok=True)
    shutil.move(tmp, d / "model.3mf")
    return public(row(conn.execute("SELECT * FROM calibrations WHERE id = ?", (cid,))))


@router.get("/{cid}")
def get_calibration(cid: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    r, _ = refresh(conn, _get(conn, cid, user))
    return public(r)


# --- Slicing and printing (hooks in printing.py) ---------------------------------------------------


def for_slice(conn, f: dict, printer_id: int) -> dict:
    """create_slice of a calibration file: its test and slot. → {"id", "tool", "calib" (for the SliceJob)}."""
    r = row(conn.execute("SELECT * FROM calibrations WHERE file_id = ? ORDER BY id DESC LIMIT 1", (f["id"],)))
    if not r or r["status"] in ("applied", "discarded"):
        raise HTTPException(409, {"code": "calibration_closed"})
    if r["printer_id"] != printer_id:
        raise HTTPException(400, {"code": "calibration_printer"})
    params = json.loads(r["params"] or "{}")
    return {
        "id": r["id"],
        "tool": r["tool"],
        "calib": {"kind": r["kind"], "params": params.get("test") or {}, "flavor": params.get("flavor")},
    }


def slice_started(conn, cid: int, sid: int) -> None:
    conn.execute(
        "UPDATE calibrations SET slice_id = ?, job_id = NULL, status = 'prepared', updated_at = ? WHERE id = ?",
        (sid, _now(), cid),
    )


def postprocess(job: slicer.SliceJob, res: dict) -> None:
    """After slicing: the test's commands into the G-code (pressure advance / temperature per layer)."""
    c = job.calib or {}
    n = calib.postprocess(
        job.workdir, res.get("output") or "", c.get("kind"), c.get("params") or {}, c.get("flavor") or "marlin"
    )
    res["calibration"] = {"kind": c.get("kind"), "commands": n}


async def on_printer_change(printer_id: int, prev: dict, cur: dict) -> None:
    """After printing.on_printer_change (jobs are up to date): a finished test print → "evaluate now"."""
    conn = db.connect()
    done = []
    try:
        for r in rows(
            conn.execute(
                "SELECT * FROM calibrations WHERE printer_id = ? AND status IN ('prepared', 'sliced', 'printing')",
                (printer_id,),
            )
        ):
            r, printed = refresh(conn, r)
            if printed:
                done.append(r)
    finally:
        conn.close()
    for r in done:
        what = (
            "Jetzt nachmessen und die Maße eintragen."
            if r["kind"] in calib.MEASURED
            else "Jetzt ausprobieren, welches Loch passt."
            if r["kind"] == "fit"
            else "Jetzt auswerten: den letzten sauberen Überhang und die längste saubere Brücke antippen."
            if r["kind"] == "overhang"
            else "Jetzt auswerten: das schönste Feld antippen."
        )
        await push.notify(
            "finished",
            "Kalibrierdruck fertig",
            what,
            f"#/more/calibrate/{r['id']}",
            f"calib-{r['id']}",
            user_id=r["user_id"],
        )


manager.listeners.append(on_printer_change)


# --- Evaluating ----------------------------------------------------------------------------------


class ChoiceIn(BaseModel):
    choice: int | None = Field(default=None, ge=1, le=200)
    bridge: int | None = Field(default=None, ge=1, le=200)  # overhang test (K3): the longest clean bridge


@router.post("/{cid}/choice")
def set_choice(
    cid: int, body: ChoiceIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """The best field (flow) or band (PA, temperature), 1-based. Shows old → new, changes nothing yet."""
    r, _ = refresh(conn, _get(conn, cid, user))
    if r["status"] in ("applied", "discarded"):
        raise HTTPException(409, {"code": "calibration_closed"})
    params = json.loads(r["params"] or "{}")
    base = json.loads(r["base_profile"] or "{}")
    if r["kind"] == "overhang":
        return _choose_limits(conn, r, params, body)
    if body.choice is None:
        raise HTTPException(400, {"code": "choice_invalid"})
    try:
        res = calib.result(r["kind"], params.get("layout") or {}, body.choice, base.get("values") or {})
    except calib.CalibError as e:
        raise HTTPException(400, {"code": str(e)}) from None
    params["result"] = res["values"]
    with transaction(conn):
        conn.execute(
            "UPDATE calibrations SET choice = ?, value = ?, params = ?, updated_at = ? WHERE id = ?",
            (body.choice, res["value"], json.dumps(params), _now(), cid),
        )
    return public(row(conn.execute("SELECT * FROM calibrations WHERE id = ?", (cid,))))


def _choose_limits(conn, r: dict, params: dict, body: ChoiceIn):
    """Overhang test: the fin (choice) and the bridge can be tapped one after the other; the result is there once
    both are."""
    if body.choice is None and body.bridge is None:
        raise HTTPException(400, {"code": "choice_invalid"})
    picks = dict(params.get("picks") or {})
    if body.choice is not None:
        picks["fin"] = body.choice
    if body.bridge is not None:
        picks["bridge"] = body.bridge
    lay = params.get("layout") or {}
    for key, part in (("fin", "fins"), ("bridge", "bridges")):
        if key in picks and not any(x["n"] == picks[key] for x in lay.get(part) or []):
            raise HTTPException(400, {"code": "choice_invalid"})
    params["picks"] = picks
    value = None
    params.pop("result", None)
    if "fin" in picks and "bridge" in picks:
        res = calib.overhang_result(lay, picks["fin"], picks["bridge"])
        params["result"], value = res["values"], res["value"]
    with transaction(conn):
        conn.execute(
            "UPDATE calibrations SET choice = ?, value = ?, params = ?, updated_at = ? WHERE id = ?",
            (picks.get("fin"), value, json.dumps(params), _now(), r["id"]),
        )
    return public(row(conn.execute("SELECT * FROM calibrations WHERE id = ?", (r["id"],))))


class MeasureIn(BaseModel):
    x: float = Field(gt=0, le=1000)
    y: float = Field(gt=0, le=1000)
    z: float | None = Field(default=None, gt=0, le=1000)


@router.post("/{cid}/measure")
def set_measure(
    cid: int, body: MeasureIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Shrinkage: the sizes the caliper shows (mm). Shows old → new, changes nothing yet."""
    r, _ = refresh(conn, _get(conn, cid, user))
    if r["status"] in ("applied", "discarded"):
        raise HTTPException(409, {"code": "calibration_closed"})
    if r["kind"] not in calib.MEASURED:
        raise HTTPException(400, {"code": "choice_invalid"})
    params = json.loads(r["params"] or "{}")
    m = body.model_dump()
    try:
        res = calib.measured(params.get("layout") or {}, params.get("test") or {}, m)
    except calib.CalibError as e:
        raise HTTPException(400, {"code": str(e)}) from None
    params["result"] = res["values"]
    params["measured"] = {k: v for k, v in m.items() if v is not None}
    with transaction(conn):
        conn.execute(
            "UPDATE calibrations SET choice = 1, value = ?, params = ?, updated_at = ? WHERE id = ?",
            (res["value"], json.dumps(params), _now(), cid),
        )
    return public(row(conn.execute("SELECT * FROM calibrations WHERE id = ?", (cid,))))


class ApplyIn(BaseModel):
    suffix: str = Field(default="kalibriert", min_length=1, max_length=30)  # name part, in the user's language


def _drop_file(conn, r: dict) -> None:
    """The test plate isn't needed anymore (kept while a job with it may still run)."""
    if not r["file_id"]:
        return
    busy = conn.execute(
        "SELECT 1 FROM jobs j JOIN slices s ON s.id = j.slice_id WHERE s.file_id = ? "
        "AND j.status IN ('queued', 'sending', 'printing', 'uploaded') LIMIT 1",
        (r["file_id"],),
    ).fetchone()
    if busy:
        return
    conn.execute("UPDATE files SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL", (_now(), r["file_id"]))
    shutil.rmtree(config.FILES_DIR / str(r["file_id"]), ignore_errors=True)


@router.post("/{cid}/apply")
async def apply_calibration(
    cid: int, body: ApplyIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Put the chosen value into the slot's own filament profile and point the slot to it."""
    r = _get(conn, cid, user)
    if r["status"] in ("applied", "discarded"):
        raise HTTPException(409, {"code": "calibration_closed"})
    params = json.loads(r["params"] or "{}")
    if not r["choice"] or not params.get("result"):
        raise HTTPException(409, {"code": "choice_missing"})
    if r["kind"] == "fit":
        return _apply_fit(conn, r, params, user)
    if r["kind"] == "overhang":
        return _apply_limits(conn, r, params, user)
    out = await tuning.apply_filament(conn, user, r["printer_id"], r["tool"], params["result"], body.suffix.strip())
    # a value the profile left to the printer: "old" is the printer's value the test started from
    base_values = json.loads(r["base_profile"] or "{}").get("values") or {}
    for k, v in out["old"].items():
        if v is None and base_values.get(k) is not None:
            out["old"][k] = base_values[k]
    params["applied"] = {"old": out["old"], "new": out["new"], "name": out["name"], "created": out["created"]}
    with transaction(conn):
        conn.execute(
            "UPDATE calibrations SET status = 'applied', profile_id = ?, params = ?, updated_at = ? WHERE id = ?",
            (out["profile_id"], json.dumps(params), _now(), cid),
        )
        _drop_file(conn, r)
    return {**public(row(conn.execute("SELECT * FROM calibrations WHERE id = ?", (cid,)))), "applied": out}


def _apply_fit(conn, r: dict, params: dict, user: dict) -> dict:
    """Fit: keep the clearance for the printer and the material (no profile is changed)."""
    c = float(params["result"]["xy_hole_compensation"])
    old = fit_for(conn, r["printer_id"], r["material"])
    params["applied"] = {
        "old": {"xy_hole_compensation": old["clearance"] if old else None},
        "new": {"xy_hole_compensation": c},
        "name": None,
        "created": old is None,
    }
    with transaction(conn):
        conn.execute(
            "INSERT INTO printer_fits(printer_id, material, clearance, calibration_id, user_id, updated_at) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT(printer_id, material) DO UPDATE SET "
            "clearance = excluded.clearance, calibration_id = excluded.calibration_id, "
            "user_id = excluded.user_id, updated_at = excluded.updated_at",
            (r["printer_id"], r["material"], c, r["id"], user["id"], _now()),
        )
        conn.execute(
            "UPDATE calibrations SET status = 'applied', params = ?, updated_at = ? WHERE id = ?",
            (json.dumps(params), _now(), r["id"]),
        )
        _drop_file(conn, r)
    return {
        **public(row(conn.execute("SELECT * FROM calibrations WHERE id = ?", (r["id"],)))),
        "applied": params["applied"],
    }


def _apply_limits(conn, r: dict, params: dict, user: dict) -> dict:
    """Overhang test: keep the limits for the printer and the material (no profile is changed)."""
    res = params["result"]
    angle = min(float(res["overhang_angle"]), calib.OVERHANG_MAX)
    length = float(res["bridge_length"])
    old = limits_for(conn, r["printer_id"], r["material"])
    params["applied"] = {
        "old": {
            "overhang_angle": old["overhang_angle"] if old else None,
            "bridge_length": old["bridge_length"] if old else None,
        },
        "new": {"overhang_angle": angle, "bridge_length": length},
        "name": None,
        "created": old is None,
    }
    with transaction(conn):
        conn.execute(
            "INSERT INTO printer_limits(printer_id, material, overhang_angle, bridge_length, calibration_id, "
            "user_id, updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT(printer_id, material) DO UPDATE SET "
            "overhang_angle = excluded.overhang_angle, bridge_length = excluded.bridge_length, "
            "calibration_id = excluded.calibration_id, user_id = excluded.user_id, "
            "updated_at = excluded.updated_at",
            (r["printer_id"], r["material"], angle, length, r["id"], user["id"], _now()),
        )
        conn.execute(
            "UPDATE calibrations SET status = 'applied', params = ?, updated_at = ? WHERE id = ?",
            (json.dumps(params), _now(), r["id"]),
        )
        _drop_file(conn, r)
    return {
        **public(row(conn.execute("SELECT * FROM calibrations WHERE id = ?", (r["id"],)))),
        "applied": params["applied"],
    }


@router.post("/{cid}/discard")
def discard_calibration(cid: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Drop the test (always possible before applying); the profile stays as it was."""
    r = _get(conn, cid, user)
    if r["status"] == "applied":
        raise HTTPException(409, {"code": "calibration_closed"})
    with transaction(conn):
        conn.execute("UPDATE calibrations SET status = 'discarded', updated_at = ? WHERE id = ?", (_now(), cid))
        _drop_file(conn, r)
    return public(row(conn.execute("SELECT * FROM calibrations WHERE id = ?", (cid,))))
