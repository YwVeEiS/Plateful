"""'Print failed' help (feature 2): pick what went wrong, get one concrete change for the next print.

After a print the user rates it (good / something went wrong) and picks the problems from pictures (web app:
lib/troubleshoot.js). The rules here turn each problem plus the context of that print into one main change with
the value before and after, and at most two tips without a setting:

- context: settings of the slice (basic, advanced, build plate), the filament profile it used (temperatures,
  flow, retraction and the profile's own limits), the printer (closed chamber, direct or Bowden extruder) and,
  if the web app sends it, the shape of the model (lib/detect.js `analyze`).
- model topics (brim, supports, quality, seam, first layer, elephant foot, support gap) go into `files.prefs`
  and apply to the next print of the model: the print page takes them and shows "suggestion active".
- material topics (temperatures, flow, retraction, fan) do the same and may also go into the slot's own filament
  profile (tuning.py, like the calibration). Nothing is sent to the printer or to Spoolman.

The rating also counts in the statistics: a finished print rated "bad" is not a success (stats.py).
"""

from __future__ import annotations

import json
import logging
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import samples, tuning, userprofiles
from .auth import current_user
from .db import get_db, row, rows, transaction
from .engine import catalog, slicer
from .engine.profiles import first_value

log = logging.getLogger("plateful.troubleshoot")
router = APIRouter(prefix="/api", tags=["troubleshoot"])

# problem → the questions the web app asks (one at most); None = no question
PROBLEMS: dict[str, tuple[str, ...] | None] = {
    "stringing": ("between", "everywhere"),
    "warping": None,
    "bed_adhesion": ("start", "later"),
    "first_layer": None,
    "gaps": None,
    "blobs": None,
    "sagging": None,
    "spaghetti": None,
    "layer_shift": None,
    "elephant_foot": None,
    "supports_hard": None,
    "zits": None,
}

# materials that warp and want a warm, closed chamber
WARPING = ("ABS", "ASA", "PC", "PA", "NYLON", "PPS")
# printers with a closed chamber, by words in the model name (others count as open)
ENCLOSED = ("p1s", "x1", "x1c", "x1e", "core one", "k1", "k2", "h2d", "h2s", "ad5m pro", "qidi")
# typical values per material when the profile has none: (nozzle, nozzle low, nozzle high, bed, bed max)
MATERIAL = {
    "PLA": (215, 190, 240, 60, 70),
    "PETG": (240, 220, 260, 75, 90),
    "ABS": (255, 230, 280, 100, 110),
    "ASA": (260, 235, 280, 100, 110),
    "TPU": (225, 200, 250, 40, 60),
    "PC": (270, 250, 300, 110, 120),
    "PA": (270, 250, 300, 90, 110),
    "NYLON": (270, 250, 300, 90, 110),
    "PET-CF": (270, 250, 300, 80, 100),
}
DEFAULTS = {
    "initial_layer_speed": 50,
    "elefant_foot_compensation": 0.0,
    "support_top_z_distance": 0.2,
    "brim_width": 5,
    "seam_position": "aligned",
    "filament_flow_ratio": 0.98,
    "fan_max_speed": 100,
}
RETRACT_MAX = {"direct": 2.0, "bowden": 6.0}
MAX_TIPS = 2

# material keys of the advanced settings → key in the filament profile (bed: per build plate, see catalog)
MATERIAL_KEYS = (
    "nozzle_temperature",
    "nozzle_temperature_initial_layer",
    "bed_temperature",
    "fan_max_speed",
    "filament_flow_ratio",
    "filament_retraction_length",
)


def _now() -> str:
    from .auth import iso, now_utc

    return iso(now_utc())


def _num(v, default=None):
    v = first_value(v)
    try:
        return float(str(v).rstrip("%")) if v not in (None, "", "nil") else default
    except ValueError:
        return default


def material_of(name: str | None) -> str:
    m = str(name or "PLA").upper().strip()
    for k in sorted(MATERIAL, key=len, reverse=True):
        if m.startswith(k):
            return k
    return m or "PLA"


def enclosed(model_id: str | None) -> bool:
    try:
        m = catalog.model(model_id)
        name = f"{m.get('label') or ''} {m.get('machine') or ''}".lower()
    except Exception:  # noqa: BLE001 – unknown or removed model
        name = str(model_id or "").lower()
    name = name.replace("_", " ")
    return any(w in name for w in ENCLOSED)


# --- Context of a print ---------------------------------------------------------------------------------------


def _profiles(conn, params: dict, model_id: str, fi: int) -> tuple[dict, dict, dict]:
    """(process, filament, machine) profiles of a slice as flat Orca dicts; empty if they can't be read."""
    process, filament, machine = {}, {}, {}
    try:
        lib = slicer.library()
    except Exception:  # noqa: BLE001 – engine not installed
        lib = None
    profiles = params.get("profiles") or {}
    system = params.get("system_profiles") or {}
    try:
        own = (profiles.get("filaments") or {}).get(str(fi)) or {}
        if own.get("id"):
            filament = userprofiles.resolve(conn, int(own["id"]), "filament", model_id)[0]
        elif lib:
            names = params.get("filaments") or []
            name = (system.get("filaments") or {}).get(str(fi)) or (names[fi] if fi < len(names) else None)
            if name:
                filament = lib.flat("filament", name)
    except Exception:  # noqa: BLE001 – profile deleted since
        filament = {}
    try:
        own = profiles.get("process") or {}
        if own.get("id"):
            process = userprofiles.resolve(conn, int(own["id"]), "process", model_id)[0]
        elif lib:
            m = catalog.model(model_id)
            name = system.get("process") or (m.get("quality") or {}).get(
                (params.get("basic") or {}).get("quality") or "standard"
            )
            if name:
                process = lib.flat("process", name)
    except Exception:  # noqa: BLE001
        process = {}
    try:
        if lib:
            m = catalog.model(model_id)
            machine = m.get("machine_flat") or lib.flat("machine", m["machine"], m.get("vendor"))
    except Exception:  # noqa: BLE001
        machine = {}
    return process, filament, machine


def _main_filament(result: dict) -> int:
    """The filament with the most grams (the one the problems most likely come from)."""
    g = result.get("grams") or []
    return max(range(len(g)), key=lambda i: g[i] or 0) if g else 0


def context(conn, job: dict, geometry: dict | None = None) -> dict:
    s = row(conn.execute("SELECT * FROM slices WHERE id = ?", (job["slice_id"],))) or {}
    params = json.loads(s.get("params") or "{}")
    result = json.loads(s.get("result") or "{}")
    prow = row(conn.execute("SELECT model FROM printers WHERE id = ?", (job["printer_id"],))) or {}
    model_id = prow.get("model") or s.get("model") or ""
    fi = _main_filament(result)
    types = result.get("filament_types") or []
    process, filament, machine = _profiles(conn, params, model_id, fi)
    material = material_of(types[fi] if fi < len(types) else first_value(filament.get("filament_type")))
    plate_type = params.get("plate_type") or "textured"
    values = catalog.advanced_defaults(process, filament, plate_type)
    mat = MATERIAL.get(material, MATERIAL["PLA"])
    values.setdefault("nozzle_temperature", mat[0])
    values.setdefault("nozzle_temperature_initial_layer", values["nozzle_temperature"])
    values.setdefault("bed_temperature", mat[3])
    for k, v in DEFAULTS.items():
        values.setdefault(k, v)
    machine_retract = _num(machine.get("retraction_length"), 0.8)
    retract = _num(filament.get("filament_retraction_length"), machine_retract)
    values["filament_retraction_length"] = round(retract, 2)
    values["filament_flow_ratio"] = round(_num(filament.get("filament_flow_ratio"), values["filament_flow_ratio"]), 3)
    advanced = params.get("advanced") or {}
    values.update(advanced)  # what this print really used
    mapping = params.get("mapping") or [0]
    bowden = machine_retract > 2.5 or "bowden" in str(first_value(machine.get("extruder_type")) or "").lower()
    return {
        "job_id": job["id"],
        "printer_id": job["printer_id"],
        "file_id": s.get("file_id"),
        "model": model_id,
        "material": material,
        "filament": fi,
        "tool": mapping[fi] if fi < len(mapping) else mapping[0],
        "enclosed": enclosed(model_id),
        "extruder": "bowden" if bowden else "direct",
        "basic": catalog.clean_basic(params.get("basic")),
        "advanced": advanced,
        "plate_type": plate_type,
        "values": values,
        "limits": {
            "nozzle_low": _num(filament.get("nozzle_temperature_range_low"), mat[1]),
            "nozzle_high": _num(filament.get("nozzle_temperature_range_high"), mat[2]),
            "bed_max": mat[4],
        },
        "geometry": geometry or {},
    }


# --- Rules ------------------------------------------------------------------------------------------------------


def _round5(v: float) -> int:
    return int(round(v / 5) * 5)


def _adv(ctx, problem, sid, key, after, text_key, scope="model", **params) -> dict:
    before = ctx["values"].get(key)
    f = catalog.ADVANCED_BY_KEY[key]
    after = catalog.clean_value(f, after)
    change = {"advanced": {key: after}}
    if key == "nozzle_temperature":  # the first layer moves with it
        first = ctx["values"].get("nozzle_temperature_initial_layer") or before
        change["advanced"]["nozzle_temperature_initial_layer"] = catalog.clean_value(
            catalog.ADVANCED_BY_KEY["nozzle_temperature_initial_layer"], first + (after - before)
        )
    return {
        "id": sid,
        "problem": problem,
        "scope": scope,
        "change": change,
        "field": key,
        "before": before,
        "after": after,
        "unit": f.get("unit"),
        "text_key": text_key,
        "params": params,
    }


def _basic(ctx, problem, sid, key, after, text_key, **params) -> dict:
    return {
        "id": sid,
        "problem": problem,
        "scope": "model",
        "change": {"basic": {key: after}},
        "field": key,
        "before": ctx["basic"].get(key),
        "after": after,
        "unit": None,
        "text_key": text_key,
        "params": params,
    }


def _tip(problem, tid) -> dict:
    return {"id": f"{problem}.tip.{tid}", "problem": problem, "scope": "tip", "text_key": f"tip_{tid}"}


def _nozzle_down(ctx, problem, sid):
    t = ctx["values"]["nozzle_temperature"]
    after = _round5(t - 10)
    if after < ctx["limits"]["nozzle_low"]:
        after = int(ctx["limits"]["nozzle_low"])
    if after >= t:
        return None
    return _adv(ctx, problem, sid, "nozzle_temperature", after, "why_nozzle_down", scope="material")


def _retract_up(ctx, problem, sid):
    r = ctx["values"]["filament_retraction_length"]
    cap = RETRACT_MAX[ctx["extruder"]]
    after = round(min(r + 0.4, cap), 2)
    if after <= r:
        return None
    return _adv(ctx, problem, sid, "filament_retraction_length", after, "why_retract_up", scope="material")


def _bed(ctx, problem, sid, delta, text_key):
    b = ctx["values"]["bed_temperature"]
    after = min(max(b + delta, 0), ctx["limits"]["bed_max"])
    if after == b:
        return None
    return _adv(ctx, problem, sid, "bed_temperature", after, text_key, scope="material")


def _brim(ctx, problem, sid, text_key="why_brim"):
    if ctx["basic"]["adhesion"] != "on":
        return _basic(ctx, problem, sid, "adhesion", "on", text_key)
    w = ctx["values"].get("brim_width") or 5
    if w < 10:
        return _adv(ctx, problem, sid + "_wider", "brim_width", min(w + 3, 20), "why_brim_wider")
    return None


def _first_slow(ctx, problem, sid):
    s = ctx["values"]["initial_layer_speed"]
    after = max(10, int(round(s * 0.8 / 5) * 5))
    if after >= s:
        return None
    return _adv(ctx, problem, sid, "initial_layer_speed", after, "why_first_slow")


def _flow(ctx, problem, sid, delta, text_key):
    f = ctx["values"]["filament_flow_ratio"]
    after = round(min(max(f + delta, 0.5), 1.5), 3)
    if after == f:
        return None
    return _adv(ctx, problem, sid, "filament_flow_ratio", after, text_key, scope="material")


def _first(*options):
    """First rule that gives a change (the others are only alternatives)."""
    for o in options:
        s = o()
        if s:
            return s
    return None


def _stringing(ctx, detail):
    p = "stringing"
    temp = lambda: _nozzle_down(ctx, p, "stringing.nozzle")  # noqa: E731
    retract = lambda: _retract_up(ctx, p, "stringing.retract")  # noqa: E731
    main = _first(retract, temp) if detail == "between" else _first(temp, retract)
    return main, ["dry", "calibrate_retract"]


def _warping(ctx, detail):
    p = "warping"
    if ctx["material"] in WARPING:
        main = _brim(ctx, p, "warping.brim")
        return main, ["chamber_preheat" if ctx["enclosed"] else "enclosure", "clean_plate"]
    main = _first(lambda: _brim(ctx, p, "warping.brim"), lambda: _bed(ctx, p, "warping.bed", 5, "why_bed_up"))
    return main, ["clean_plate", "draft"]


def _toppled(ctx, p):
    """Comes off later / spaghetti / fell over: bigger contact area, then supports where something overhangs."""
    g = ctx["geometry"]
    sup = None
    if ctx["basic"]["supports"] == "off" and (g.get("overhang") or 0) > 0:
        sup = lambda: _basic(ctx, p, f"{p}.supports", "supports", "auto", "why_supports")  # noqa: E731
    opts = [lambda: _brim(ctx, p, f"{p}.brim", "why_brim_tall")]
    if sup:
        opts.append(sup)
    opts.append(lambda: _bed(ctx, p, f"{p}.bed", 5, "why_bed_up"))
    return _first(*opts)


def _bed_adhesion(ctx, detail):
    p = "bed_adhesion"
    if detail == "later":
        return _toppled(ctx, p), ["clean_plate", "tall_slow"]
    main = _first(
        lambda: _bed(ctx, p, "bed_adhesion.bed", 5, "why_bed_up"), lambda: _first_slow(ctx, p, "bed_adhesion.speed")
    )
    return main, ["clean_plate", "z_offset"]


def _first_layer(ctx, detail):
    return _first_slow(ctx, "first_layer", "first_layer.speed"), ["z_offset", "clean_plate"]


def _gaps(ctx, detail):
    p = "gaps"
    if ctx["basic"]["quality"] == "fast":
        return _basic(ctx, p, "gaps.quality", "quality", "standard", "why_quality"), ["calibrate_flow", "clog"]
    return _flow(ctx, p, "gaps.flow", 0.03, "why_flow_up"), ["calibrate_flow", "clog"]


def _blobs(ctx, detail):
    return _flow(ctx, "blobs", "blobs.flow", -0.03, "why_flow_down"), ["calibrate_flow", "dry"]


def _zits(ctx, detail):
    p = "zits"

    def seam():
        if ctx["values"].get("seam_position") == "back":
            return None
        return _adv(ctx, p, "zits.seam", "seam_position", "back", "why_seam")

    return _first(seam, lambda: _flow(ctx, p, "zits.flow", -0.03, "why_flow_down")), ["dry"]


def _sagging(ctx, detail):
    p = "sagging"
    if ctx["basic"]["supports"] == "off":
        main = _basic(ctx, p, "sagging.supports", "supports", "auto", "why_supports")
    else:
        fan = ctx["values"].get("fan_max_speed") or 0
        main = (
            _adv(ctx, p, "sagging.fan", "fan_max_speed", 100, "why_fan", scope="material")
            if fan < 100 and ctx["material"] not in WARPING
            else None
        )
    return main, ["orient", "cooling"]


def _spaghetti(ctx, detail):
    return _toppled(ctx, "spaghetti"), ["clean_plate", "watch_first"]


def _layer_shift(ctx, detail):
    return None, ["belts", "collision"]


def _elephant_foot(ctx, detail):
    p = "elephant_foot"
    efc = ctx["values"].get("elefant_foot_compensation") or 0
    if efc < 0.15:
        main = _adv(ctx, p, "elephant_foot.efc", "elefant_foot_compensation", 0.15, "why_efc")
    else:
        main = _first(
            lambda: _bed(ctx, p, "elephant_foot.bed", -5, "why_bed_down"),
            lambda: _adv(
                ctx, p, "elephant_foot.efc", "elefant_foot_compensation", round(min(efc + 0.05, 1), 2), "why_efc"
            ),
        )
    return main, ["z_offset"]


def _supports_hard(ctx, detail):
    p = "supports_hard"
    z = ctx["values"].get("support_top_z_distance") or 0.2
    main = _adv(ctx, p, "supports_hard.gap", "support_top_z_distance", round(min(z + 0.05, 1), 2), "why_support_gap")
    return main, ["support_pliers"]


RULES = {
    "stringing": _stringing,
    "warping": _warping,
    "bed_adhesion": _bed_adhesion,
    "first_layer": _first_layer,
    "gaps": _gaps,
    "blobs": _blobs,
    "sagging": _sagging,
    "spaghetti": _spaghetti,
    "layer_shift": _layer_shift,
    "elephant_foot": _elephant_foot,
    "supports_hard": _supports_hard,
    "zits": _zits,
}
assert set(RULES) == set(PROBLEMS)


def suggest(ctx: dict, problems: list[dict]) -> list[dict]:
    """One main change per problem (if one helps and is within the limits) plus at most two tips.
    Two problems that would change the same value: the first one wins, the second shows only its tips."""
    out, seen_keys = [], set()
    for p in problems:
        main, tips = RULES[p["id"]](ctx, p.get("detail"))
        if main:
            keys = {(k, kk) for k, d in main["change"].items() for kk in d}
            if keys & seen_keys:
                main = None
            else:
                seen_keys |= keys
                out.append(main)
        for t in tips[:MAX_TIPS]:
            out.append(_tip(p["id"], t))
    return out


# --- API ----------------------------------------------------------------------------------------------------------


def _job(conn, job_id: int) -> dict:
    j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
    if not j:
        raise HTTPException(404, {"code": "job_not_found"})
    if j["status"] not in ("done", "failed", "cancelled"):
        raise HTTPException(409, {"code": "job_running"})
    return j


def _latest(conn, job_id: int) -> dict | None:
    return row(conn.execute("SELECT * FROM print_feedback WHERE job_id = ? ORDER BY id DESC LIMIT 1", (job_id,)))


def _profile_offer(conn, ctx: dict) -> dict | None:
    """The slot's filament profile, if the slot still holds the material of that print (otherwise the values
    would go into the profile of another filament)."""
    try:
        cur = tuning.slot_profile(conn, ctx["printer_id"], ctx["tool"])
    except HTTPException:
        return None
    if material_of(cur["material"]) != ctx["material"]:
        return None
    return {
        "printer_id": ctx["printer_id"],
        "tool": ctx["tool"],
        "slot": tuning.slot_label(cur["tool"]),
        "profile": cur["name"],
        "own": cur["own"],
    }


def public(conn, f: dict | None, ctx: dict | None = None) -> dict | None:
    if not f:
        return None
    out = {
        "id": f["id"],
        "job_id": f["job_id"],
        "rating": f["rating"],
        "problems": json.loads(f["problems"]),
        "suggestions": json.loads(f["suggestions"]),
        "applied": json.loads(f["applied"]),
        "profile_id": f["profile_id"],
        "created_at": f["created_at"],
    }
    if ctx is not None:
        out["context"] = {
            "material": ctx["material"],
            "enclosed": ctx["enclosed"],
            "extruder": ctx["extruder"],
            "printer_id": ctx["printer_id"],
            "tool": ctx["tool"],
            "file_id": ctx["file_id"],
        }
        out["profile_offer"] = (
            _profile_offer(conn, ctx) if any(s["scope"] == "material" for s in out["suggestions"]) else None
        )
    return out


@router.get("/jobs/{job_id}/feedback")
def get_feedback(job_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    j = _job(conn, job_id)
    f = _latest(conn, j["id"])
    # B9: a learning model gets its own "what to check" on the rating card
    return {"feedback": public(conn, f, context(conn, j) if f else None), "learn": samples.learn_for_job(conn, j)}


class ProblemIn(BaseModel):
    id: str
    detail: str | None = None


class FeedbackIn(BaseModel):
    rating: str = Field(pattern="^(good|bad)$")
    problems: list[ProblemIn] = Field(default_factory=list, max_length=len(PROBLEMS))
    geometry: dict | None = None


def _clean_geometry(g: dict | None) -> dict:
    out = {}
    for k in ("overhang", "footprint", "height"):
        v = (g or {}).get(k)
        if isinstance(v, (int, float)) and v >= 0:
            out[k] = float(v)
    for k in ("supports", "adhesion"):
        if isinstance((g or {}).get(k), str):
            out[k] = g[k][:20]
    return out


@router.post("/jobs/{job_id}/feedback")
def post_feedback(
    job_id: int, body: FeedbackIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Rate a finished print. 'bad' with problems → suggestions for the next print (nothing is applied yet)."""
    j = _job(conn, job_id)
    problems, seen = [], set()
    for p in body.problems:
        if p.id not in PROBLEMS:
            raise HTTPException(400, {"code": "problem_unknown", "detail": p.id})
        if p.id in seen:
            continue
        seen.add(p.id)
        allowed = PROBLEMS[p.id]
        problems.append({"id": p.id, "detail": p.detail if allowed and p.detail in allowed else None})
    if body.rating == "good":
        problems = []
    ctx = context(conn, j, _clean_geometry(body.geometry))
    suggestions = suggest(ctx, problems)
    conn.execute(
        "INSERT INTO print_feedback(job_id, user_id, rating, problems, suggestions) VALUES (?,?,?,?,?)",
        (j["id"], user["id"], body.rating, json.dumps(problems), json.dumps(suggestions)),
    )
    return {"feedback": public(conn, _latest(conn, j["id"]), ctx)}


class ApplyIn(BaseModel):
    suggestions: list[str] = Field(default_factory=list, max_length=50)
    to_profile: bool = False
    suffix: str = Field(default="angepasst", min_length=1, max_length=30)  # profile name "<filament> · <suffix> (…)"


def _file_prefs(conn, file_id: int) -> dict:
    r = row(conn.execute("SELECT prefs FROM files WHERE id = ?", (file_id,)))
    try:
        return json.loads((r or {}).get("prefs") or "{}")
    except ValueError:
        return {}


def _next_active(conn, file_id: int, prefs: dict) -> dict | None:
    """The suggestion for the next print, as long as that print hasn't been done: a print of the model that
    finished after it was set ends it."""
    nxt = prefs.get("next")
    if not nxt:
        return None
    done = conn.execute(
        "SELECT 1 FROM jobs j JOIN slices s ON s.id = j.slice_id WHERE s.file_id = ? AND j.status = 'done' "
        "AND j.started_at IS NOT NULL AND j.started_at > ? LIMIT 1",
        (file_id, nxt.get("at") or ""),
    ).fetchone()
    return None if done else nxt


@router.post("/jobs/{job_id}/feedback/apply")
async def apply_feedback(
    job_id: int, body: ApplyIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Take the chosen suggestions for the next print of the model, material ones on request also into the
    slot's own filament profile."""
    j = _job(conn, job_id)
    f = _latest(conn, j["id"])
    if not f or f["rating"] != "bad":
        raise HTTPException(409, {"code": "feedback_missing"})
    by_id = {s["id"]: s for s in json.loads(f["suggestions"]) if s["scope"] != "tip"}
    chosen = [by_id[i] for i in dict.fromkeys(body.suggestions) if i in by_id]
    if not chosen:
        raise HTTPException(400, {"code": "nothing_chosen"})
    ctx = context(conn, j)
    out: dict = {"next": None, "profile": None}
    file_ok = ctx["file_id"] and row(
        conn.execute("SELECT id FROM files WHERE id = ? AND deleted_at IS NULL AND kind = 'model'", (ctx["file_id"],))
    )
    if file_ok:
        prefs = _file_prefs(conn, ctx["file_id"])
        nxt = _next_active(conn, ctx["file_id"], prefs) or {"basic": {}, "advanced": {}, "items": []}
        items = {it["id"]: it for it in nxt.get("items") or []}
        for s in chosen:
            for k, v in (s["change"].get("basic") or {}).items():
                nxt["basic"][k] = v
            for k, v in (s["change"].get("advanced") or {}).items():
                nxt["advanced"][k] = v
            items[s["id"]] = {
                "id": s["id"],
                "problem": s["problem"],
                "field": s["field"],
                "before": s["before"],
                "after": s["after"],
                "unit": s["unit"],
            }
        nxt.update(items=list(items.values()), source=f"feedback:{f['id']}", at=_now(), job_id=j["id"])
        prefs["next"] = nxt
        conn.execute("UPDATE files SET prefs = ? WHERE id = ?", (json.dumps(prefs), ctx["file_id"]))
        out["next"] = nxt
    profile_id = None
    if body.to_profile:
        material = [s for s in chosen if s["scope"] == "material"]
        if not material:
            raise HTTPException(400, {"code": "nothing_for_profile"})
        if not _profile_offer(conn, ctx):
            raise HTTPException(409, {"code": "slot_changed"})
        values: dict = {}
        bed_keys = catalog.PLATE_TEMP_KEYS.get(catalog.PLATES.get(ctx["plate_type"], catalog.PLATES["textured"]), ())
        for s in material:
            for k, v in (s["change"].get("advanced") or {}).items():
                if k == "bed_temperature":
                    if bed_keys:
                        values[bed_keys[0]] = v
                elif k in MATERIAL_KEYS:
                    values[k] = v
        res = await tuning.apply_filament(
            conn, user, ctx["printer_id"], ctx["tool"], values, suffix=body.suffix.strip() or "angepasst"
        )
        profile_id = res["profile_id"]
        out["profile"] = res
    if not file_ok and not profile_id:
        raise HTTPException(409, {"code": "file_gone"})
    with transaction(conn):
        conn.execute(
            "UPDATE print_feedback SET applied = ?, profile_id = COALESCE(?, profile_id) WHERE id = ?",
            (json.dumps([s["id"] for s in chosen]), profile_id, f["id"]),
        )
    return out


@router.get("/files/{file_id}/prefs")
def get_prefs(file_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Settings for the next print of a model (from the 'print failed' help), null when used up."""
    from .printing import _get_file

    r = _get_file(conn, file_id, user)
    return {"next": _next_active(conn, r["id"], _file_prefs(conn, r["id"]))}


@router.delete("/files/{file_id}/prefs/next")
def delete_next(file_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """'Undo': the next print uses the normal settings again."""
    from .printing import _get_file

    r = _get_file(conn, file_id, user)
    prefs = _file_prefs(conn, r["id"])
    prefs.pop("next", None)
    conn.execute("UPDATE files SET prefs = ? WHERE id = ?", (json.dumps(prefs), r["id"]))
    return {"ok": True}


def ratings(conn, job_ids: list[int]) -> dict[int, str]:
    """Latest rating per job (for the history)."""
    out: dict[int, str] = {}
    for i in range(0, len(job_ids), 500):
        part = job_ids[i : i + 500]
        for r in rows(
            conn.execute(
                f"SELECT job_id, rating FROM print_feedback WHERE id IN (SELECT MAX(id) FROM print_feedback "
                f"WHERE job_id IN ({','.join('?' * len(part))}) GROUP BY job_id)",
                part,
            )
        ):
            out[r["job_id"]] = r["rating"]
    return out
