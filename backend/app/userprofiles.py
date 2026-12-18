"""Own slicer profiles (filament, process and printer).

An own profile only stores the values that differ from the system profile (`inherits` + `data`), the way
Orca and Bambu Studio store their user profiles. When slicing it is resolved for the chosen printer:
if the base profile doesn't belong to this printer (e.g. Bambu's "Generic PLA" on the U1) or is missing,
Plateful takes the printer's matching profile (same material or nearest layer height) and puts the
own values on top; printer-specific G-code is dropped then.
"""

from __future__ import annotations

import asyncio
import io
import json
import re
import sqlite3
import zipfile
from datetime import UTC, datetime
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from .auth import current_user
from .db import connect, get_db, row, rows, transaction
from .engine import catalog, machines, slicer
from .engine.profiles import ProfileError, first_value

router = APIRouter(prefix="/api/profiles", tags=["profiles"])

KINDS = ("filament", "process")  # editable in the profile editor
ALL_KINDS = ("filament", "process", "machine")
MAX_UPLOAD = 20 * 1024 * 1024
MAX_KEYS = 800
MAX_VALUE = 50_000

# the slicers' bookkeeping entries: don't store them as values
META_KEYS = {
    "name",
    "inherits",
    "from",
    "instantiation",
    "setting_id",
    "version",
    "type",
    "description",
    "compatible_printers",
    "compatible_printers_condition",
    "compatible_prints",
    "compatible_prints_condition",
    "filament_settings_id",
    "print_settings_id",
    "printer_settings_id",
    "base_id",
    "user_id",
    "updated_time",
    "is_custom_defined",
    "renamed_from",
    "filament_id",
}
# never take over: post_process runs commands on the machine that slices
BLOCKED_KEYS = {"post_process"}
# printer profiles: never keep connection details or credentials of the slicer's printer host
MACHINE_BLOCKED = {
    "print_host",
    "print_host_webui",
    "printhost_apikey",
    "printhost_cafile",
    "printhost_user",
    "printhost_password",
    "printhost_port",
    "printhost_authorization_type",
    "host_type",
}
# a printer profile may carry a lot of G-code
MACHINE_MAX_VALUE = 200_000
_KEY = re.compile(r"[a-z0-9_]{1,80}")

# Fields in the profile editor. Process: the advanced fields without filament; filament: its own list.
# "also": more Orca keys that get the same value (first layer).
FILAMENT_FIELDS: list[dict] = [
    {
        "key": "nozzle_temperature",
        "group": "temperature",
        "type": "int",
        "min": 150,
        "max": 350,
        "step": 5,
        "unit": "°C",
    },
    {
        "key": "nozzle_temperature_initial_layer",
        "group": "temperature",
        "type": "int",
        "min": 150,
        "max": 350,
        "step": 5,
        "unit": "°C",
    },
    {
        "key": "textured_plate_temp",
        "group": "temperature",
        "type": "int",
        "min": 0,
        "max": 130,
        "step": 5,
        "unit": "°C",
        "also": ["textured_plate_temp_initial_layer"],
    },
    {
        "key": "hot_plate_temp",
        "group": "temperature",
        "type": "int",
        "min": 0,
        "max": 130,
        "step": 5,
        "unit": "°C",
        "also": ["hot_plate_temp_initial_layer"],
    },
    {
        "key": "cool_plate_temp",
        "group": "temperature",
        "type": "int",
        "min": 0,
        "max": 130,
        "step": 5,
        "unit": "°C",
        "also": ["cool_plate_temp_initial_layer"],
    },
    {
        "key": "eng_plate_temp",
        "group": "temperature",
        "type": "int",
        "min": 0,
        "max": 130,
        "step": 5,
        "unit": "°C",
        "also": ["eng_plate_temp_initial_layer"],
    },
    {
        "key": "supertack_plate_temp",
        "group": "temperature",
        "type": "int",
        "min": 0,
        "max": 130,
        "step": 5,
        "unit": "°C",
        "also": ["supertack_plate_temp_initial_layer"],
    },
    {"key": "fan_min_speed", "group": "cooling", "type": "int", "min": 0, "max": 100, "step": 5, "unit": "%"},
    {"key": "fan_max_speed", "group": "cooling", "type": "int", "min": 0, "max": 100, "step": 5, "unit": "%"},
    {"key": "filament_flow_ratio", "group": "flow", "type": "float", "min": 0.5, "max": 1.5, "step": 0.01},
    {
        "key": "filament_max_volumetric_speed",
        "group": "flow",
        "type": "float",
        "min": 0.5,
        "max": 80,
        "step": 0.5,
        "unit": "mm³/s",
    },
    {"key": "enable_pressure_advance", "group": "flow", "type": "bool"},
    {"key": "pressure_advance", "group": "flow", "type": "float", "min": 0, "max": 2, "step": 0.001},
    {
        "key": "filament_retraction_length",
        "group": "flow",
        "type": "float",
        "min": 0,
        "max": 10,
        "step": 0.1,
        "unit": "mm",
    },
    {
        "key": "filament_retraction_speed",
        "group": "flow",
        "type": "int",
        "min": 5,
        "max": 100,
        "step": 1,
        "unit": "mm/s",
    },
    {
        "key": "filament_shrink",
        "group": "material",
        "type": "float",
        "min": 90,
        "max": 110,
        "step": 0.1,
        "unit": "%",
        "pct": True,
    },
    {
        "key": "filament_shrinkage_compensation_z",
        "group": "material",
        "type": "float",
        "min": 90,
        "max": 110,
        "step": 0.1,
        "unit": "%",
        "pct": True,
    },
    {
        "key": "filament_density",
        "group": "material",
        "type": "float",
        "min": 0.5,
        "max": 3,
        "step": 0.01,
        "unit": "g/cm³",
    },
    {"key": "filament_cost", "group": "material", "type": "float", "min": 0, "max": 1000, "step": 0.5, "unit": "€/kg"},
]
PROCESS_FIELDS: list[dict] = [f for f in catalog.ADVANCED if f.get("scope") != "filament"]
FIELDS = {"filament": FILAMENT_FIELDS, "process": PROCESS_FIELDS}
FIELDS_BY_KEY = {k: {f["key"]: f for f in v} for k, v in FIELDS.items()}


class UserProfileError(Exception):
    pass


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


# --- Check and read values -----------------------------------------------------------


def clean_data(data: dict, kind: str = "") -> dict:
    """Only Orca keys with text or text-list values, without bookkeeping entries."""
    out: dict = {}
    limit = MACHINE_MAX_VALUE if kind == "machine" else MAX_VALUE
    meta = META_KEYS - {"printer_model"} if kind == "machine" else META_KEYS
    for k, v in (data or {}).items():
        if not isinstance(k, str) or not _KEY.fullmatch(k) or k in meta or k in BLOCKED_KEYS:
            continue
        if kind == "machine" and k in MACHINE_BLOCKED:
            continue
        if isinstance(v, bool):
            v = "1" if v else "0"
        if isinstance(v, (int, float)):
            v = str(v)
        if isinstance(v, list):
            v = [
                "1" if x is True else "0" if x is False else str(x) for x in v if isinstance(x, (str, int, float, bool))
            ][:64]
            if sum(len(x) for x in v) > limit:
                continue
        elif not isinstance(v, str) or len(v) > limit:
            continue
        out[k] = v
        if len(out) >= MAX_KEYS:
            break
    return out


def detect_kind(d: dict, path: str = "") -> str | None:
    """filament, process, machine or None (unknown)."""
    t = str(d.get("type") or "").lower()
    if t in ("filament", "process"):
        return t
    if t in ("machine", "printer"):
        return "machine"
    parts = {p.lower() for p in PurePosixPath(path).parts[:-1]}
    if parts & {"filament", "filaments"}:
        return "filament"
    if parts & {"process", "print"}:
        return "process"
    if parts & {"machine", "printer"}:
        return "machine"
    if "printer_settings_id" in d or "printable_area" in d or "printer_model" in d:
        return "machine"
    if "filament_settings_id" in d or "filament_type" in d or "nozzle_temperature" in d:
        return "filament"
    if "print_settings_id" in d or "layer_height" in d or "wall_loops" in d:
        return "process"
    return None


def parse_upload(filename: str, content: bytes) -> list[dict]:
    """A JSON file or a package (.zip, .orca_filament, .bbsflmt, .bbscfg …) → list of
    {kind, name, inherits, data} or {skip, name, reason}."""
    items: list[tuple[str, bytes]] = []
    if content[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as z:
                total = 0
                for info in z.infolist():
                    n = info.filename
                    if (
                        info.is_dir()
                        or not n.lower().endswith(".json")
                        or n.rsplit("/", 1)[-1] == "bundle_structure.json"
                    ):
                        continue
                    total += info.file_size
                    if total > 50 * MAX_UPLOAD or len(items) >= 200:
                        raise UserProfileError("import_too_large")
                    items.append((n, z.read(info)))
        except zipfile.BadZipFile:
            raise UserProfileError("import_invalid") from None
    else:
        items.append((filename or "profil.json", content))
    out: list[dict] = []
    for path, raw in items:
        stem = PurePosixPath(path).name.rsplit(".", 1)[0]
        try:
            d = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError):
            out.append({"skip": True, "name": stem, "reason": "not_json"})
            continue
        if not isinstance(d, dict):
            out.append({"skip": True, "name": stem, "reason": "not_json"})
            continue
        kind = detect_kind(d, path)
        name = str(d.get("name") or stem).strip()[:120] or stem
        if kind is None:
            out.append({"skip": True, "name": name, "reason": "not_profile"})
            continue
        inherits = str(d.get("inherits") or "").strip()[:200]
        data = clean_data(d, kind)
        if not data and not inherits:
            out.append({"skip": True, "name": name, "reason": "empty"})
            continue
        out.append({"kind": kind, "name": name, "inherits": inherits, "data": data})
    return out


# --- Resolve for a printer ----------------------------------------------------------


def _variants(name: str) -> list[str]:
    """Orca user profiles call U1 profiles "0.20 Standard @…", the system profiles "0.20mm Standard @…"."""
    if not name:
        return []
    return list(dict.fromkeys([name, re.sub(r"^(\d+\.\d+) ", r"\1mm ", name)]))


def _chain(conn, kind: str, prof: dict) -> tuple[str, dict]:
    """If an own profile inherits from another own one (e.g. from a package): merge the values."""
    inherits, data, seen = prof["inherits"], dict(prof["data"]), {prof["name"]}
    for _ in range(5):
        if not inherits or inherits in seen:
            break
        parent = row(
            conn.execute(
                "SELECT name, inherits, data FROM user_profiles WHERE kind = ? AND name = ? ORDER BY id LIMIT 1",
                (kind, inherits),
            )
        )
        if not parent:
            break
        seen.add(parent["name"])
        data = {**json.loads(parent["data"] or "{}"), **data}
        inherits = parent["inherits"]
    return inherits, data


def _base(lib, model_id: str, kind: str, inherits: str, data: dict) -> tuple[dict, bool, bool]:
    """System profile as the base: (flat profile, fallback taken?, drop the file's G-code?).
    The same names exist at several vendors ("Generic PLA" at Bambu and Snapmaker): if the profile the
    name normally refers to doesn't fit the printer, the G-code probably comes from another one."""
    m = catalog.model(model_id)
    material = None
    for n in _variants(inherits):
        for vendor in (m["vendor"], None):
            try:
                flat = lib.flat(kind, n, vendor)
            except ProfileError:
                continue
            if catalog.fits(flat, m):
                try:
                    foreign = not catalog.fits(lib.flat(kind, n), m)
                except ProfileError:
                    foreign = False
                return flat, False, foreign
            material = material or first_value(flat.get("filament_type"))
    if kind == "process":
        return _similar_process(lib, m, inherits, data), True, True
    material = first_value(data.get("filament_type")) or material or "PLA"
    vendor = first_value(data.get("filament_vendor"))
    try:
        name = catalog.pick_filament(lib, model_id, str(material), None, vendor)
    except KeyError:
        name = catalog.pick_filament(lib, model_id, "PLA")
    return lib.flat("filament", name), True, True


def _words(s: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9.]+", s.lower().split("@")[0]) if w and not re.fullmatch(r"[\d.]+(mm)?", w)}


def _similar_process(lib, m: dict, inherits: str, data: dict) -> dict:
    """Fallback for an unknown process base profile: the printer's profile with the same layer height
    (from the values or the name, e.g. "0.08 Extra Fine …") and the most similar name."""
    want = first_value(data.get("layer_height"))
    if want is None:
        hit = re.match(r"\s*(\d+\.\d+)", inherits or "")
        want = hit.group(1) if hit else None
    try:
        want = float(want) if want is not None else None
    except (TypeError, ValueError):
        want = None
    if want is None:
        return slicer._nearest_process(lib, m, None)  # noqa: SLF001
    hint = _words(inherits)
    best = None
    for name in catalog.compatible_profiles(lib, "process", m):
        try:
            p = lib.flat("process", name, m["vendor"])
            lh = float(first_value(p.get("layer_height")))
        except (ProfileError, TypeError, ValueError):
            continue
        words = _words(name)
        score = (round(abs(lh - want), 3), -len(hint & words), "standard" not in words, len(name))
        if best is None or score < best[0]:
            best = (score, p)
    return best[1] if best else slicer._nearest_process(lib, m, want)  # noqa: SLF001


def apply_data(base: dict, data: dict, kind: str, foreign: bool) -> dict:
    """Put own values on top of the system profile. Unknown keys are dropped (Orca would abort
    otherwise); with a fallback profile also G-code written for another printer."""
    known = FIELDS_BY_KEY[kind]
    for k, v in data.items():
        if k in BLOCKED_KEYS or (k not in base and k not in known and k not in catalog.ADVANCED_BY_KEY):
            continue
        if foreign and (k.endswith("_gcode") or k == "filament_vendor"):
            continue
        old = base.get(k)
        if isinstance(old, list) and isinstance(v, str):
            v = [v] * max(1, len(old))
        elif isinstance(old, str) and isinstance(v, list):
            if not v:
                continue
            v = v[0]
        elif old is None and kind == "filament" and isinstance(v, str):
            v = [v]  # filament values are lists (per filament)
        base[k] = v
    return base


def get_profile(conn, pid: int, kind: str | None = None) -> dict:
    r = row(conn.execute("SELECT * FROM user_profiles WHERE id = ?", (pid,)))
    if not r or (kind and r["kind"] != kind):
        raise HTTPException(400, {"code": "profile_unknown"})
    r["data"] = json.loads(r["data"] or "{}")
    return r


def resolve(conn, pid: int, kind: str, model_id: str) -> tuple[dict, dict]:
    """Own profile → (flat Orca profile for the printer, info {id, name, base, fallback})."""
    prof = get_profile(conn, pid, kind)
    inherits, data = _chain(conn, kind, prof)
    try:
        base, fallback, foreign = _base(slicer.library(), model_id, kind, inherits, data)
    except (ProfileError, slicer.SliceError) as e:
        raise HTTPException(503, {"code": "profile_missing", "detail": str(e)}) from None
    base_name = base.get("name", "")
    flat = apply_data(base, data, kind, foreign)
    return flat, {"id": prof["id"], "name": prof["name"], "base": base_name, "fallback": fallback}


# --- API -------------------------------------------------------------------------------


def _can_edit(user: dict, r: dict) -> bool:
    return user["role"] == "admin" or r["user_id"] == user["id"]


def _public(r: dict, user: dict) -> dict:
    data = r["data"] if isinstance(r["data"], dict) else json.loads(r["data"] or "{}")
    return {
        "id": r["id"],
        "kind": r["kind"],
        "name": r["name"],
        "inherits": r["inherits"],
        "owner": r.get("owner") or "",
        "editable": _can_edit(user, r),
        "values": len(data),
        "material": str(first_value(data.get("filament_type")) or ""),
        "updated_at": r["updated_at"],
    }


def _models(conn) -> list[str]:
    ms = [r["model"] for r in conn.execute("SELECT DISTINCT model FROM printers") if catalog.known(r["model"])]
    return ms or list(catalog.MODELS)


def _values(kind: str, data: dict) -> dict:
    out = {}
    for f in FIELDS[kind]:
        if f["key"] in data:
            v = catalog.field_value(f, data[f["key"]])
            if v is not None:
                out[f["key"]] = v
    return out


def _write_values(kind: str, data: dict, values: dict) -> dict:
    """Values from the editor into the profile (None = value of the base profile)."""
    by_key = FIELDS_BY_KEY[kind]
    for k, v in (values or {}).items():
        f = by_key.get(k)
        if not f:
            continue
        keys = [k, *f.get("also", [])]
        if v is None:
            for key in keys:
                data.pop(key, None)
            continue
        c = catalog.clean_value(f, v)
        if c is None:
            raise HTTPException(400, {"code": "value_invalid", "detail": k})
        for key in keys:
            data[key] = catalog.orca_value(f, c)
    return data


@router.get("")
def list_profiles(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    rs = rows(
        conn.execute(
            "SELECT p.*, COALESCE(NULLIF(u.display_name, ''), u.username, '') AS owner "
            "FROM user_profiles p LEFT JOIN users u ON u.id = p.user_id "
            "ORDER BY p.kind, p.name COLLATE NOCASE"
        )
    )
    return {"profiles": [_public(r, user) for r in rs]}


@router.get("/bases")
def list_bases(kind: str, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """System profiles a new profile can build on: those of the set-up printers."""
    if kind not in KINDS:
        raise HTTPException(400, {"code": "kind_unknown"})
    lib = slicer.library()
    out: dict[str, list[str]] = {}
    try:
        for mid in _models(conn):
            m = catalog.model(mid)
            for n in catalog.compatible_profiles(lib, kind, m):
                out.setdefault(n, [])
                if m["label"] not in out[n]:
                    out[n].append(m["label"])
    except ProfileError as e:
        raise HTTPException(503, {"code": "profile_missing", "detail": str(e)}) from None
    return {"bases": [{"name": n, "printers": p} for n, p in sorted(out.items(), key=lambda x: x[0].lower())]}


@router.get("/{pid}")
def get_one(
    pid: int, model: str | None = None, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    r = row(
        conn.execute(
            "SELECT p.*, COALESCE(NULLIF(u.display_name, ''), u.username, '') AS owner "
            "FROM user_profiles p LEFT JOIN users u ON u.id = p.user_id WHERE p.id = ?",
            (pid,),
        )
    )
    if not r:
        raise HTTPException(404, {"code": "profile_unknown"})
    r["data"] = json.loads(r["data"] or "{}")
    kind = r["kind"]
    models = _models(conn)
    if kind == "machine":
        return {
            **_public(r, user),
            "fields": [],
            "defaults": {},
            "set": {},
            "other": sorted(r["data"]),
            "model": None,
            "models": [],
            "base": _machine_base(r["inherits"])[0],
            "fallback": False,
        }
    model_id = model if model and model in models else models[0]
    inherits, data = _chain(conn, kind, r)
    try:
        base, fallback, _ = _base(slicer.library(), model_id, kind, inherits, data)
    except (ProfileError, slicer.SliceError) as e:
        raise HTTPException(503, {"code": "profile_missing", "detail": str(e)}) from None
    defaults = {}
    for f in FIELDS[kind]:
        v = catalog.field_value(f, base.get(f["key"]))
        if v is not None:
            defaults[f["key"]] = v
    known = {k for f in FIELDS[kind] for k in (f["key"], *f.get("also", []))}
    return {
        **_public(r, user),
        "fields": FIELDS[kind],
        "defaults": defaults,
        "set": _values(kind, r["data"]),
        "other": sorted(k for k in r["data"] if k not in known),
        "model": model_id,
        "models": [{"id": mid, "label": catalog.model(mid)["label"]} for mid in models],
        "base": base.get("name", ""),
        "fallback": fallback,
    }


class ProfileIn(BaseModel):
    kind: str
    name: str = Field(min_length=1, max_length=120)
    inherits: str = Field(default="", max_length=200)
    values: dict = Field(default_factory=dict)


class ProfilePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    values: dict = Field(default_factory=dict)  # field → value, None = back to the base profile


def _name_taken(conn, kind: str, name: str, user_id: int, not_id: int = 0) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM user_profiles WHERE kind = ? AND name = ? AND user_id = ? AND id != ?",
            (kind, name, user_id, not_id),
        ).fetchone()
    )


@router.post("")
def create_profile(body: ProfileIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    if body.kind not in KINDS:
        raise HTTPException(400, {"code": "kind_unknown"})
    name = body.name.strip()
    if not name:
        raise HTTPException(400, {"code": "name_missing"})
    if body.inherits and not any(slicer.library().raw(body.kind, n) for n in _variants(body.inherits)):
        raise HTTPException(400, {"code": "profile_unknown"})
    data = _write_values(body.kind, {}, body.values)
    with transaction(conn):
        if _name_taken(conn, body.kind, name, user["id"]):
            raise HTTPException(409, {"code": "name_taken"})
        cur = conn.execute(
            "INSERT INTO user_profiles(user_id, kind, name, inherits, data) VALUES (?,?,?,?,?)",
            (user["id"], body.kind, name, body.inherits, json.dumps(data)),
        )
    return {"id": cur.lastrowid}


@router.put("/{pid}")
def update_profile(
    pid: int, body: ProfilePatch, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    r = row(conn.execute("SELECT * FROM user_profiles WHERE id = ?", (pid,)))
    if not r:
        raise HTTPException(404, {"code": "profile_unknown"})
    if not _can_edit(user, r):
        raise HTTPException(403, {"code": "not_owner"})
    data = json.loads(r["data"] or "{}")
    if r["kind"] in KINDS:
        data = _write_values(r["kind"], data, body.values)
    name = body.name.strip() if body.name else r["name"]
    with transaction(conn):
        if name != r["name"] and _name_taken(conn, r["kind"], name, r["user_id"] or user["id"], pid):
            raise HTTPException(409, {"code": "name_taken"})
        conn.execute(
            "UPDATE user_profiles SET name = ?, data = ?, updated_at = ? WHERE id = ?",
            (name, json.dumps(data), _now(), pid),
        )
    return {"ok": True}


@router.delete("/{pid}")
def delete_profile(pid: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    r = row(conn.execute("SELECT * FROM user_profiles WHERE id = ?", (pid,)))
    if not r:
        raise HTTPException(404, {"code": "profile_unknown"})
    if not _can_edit(user, r):
        raise HTTPException(403, {"code": "not_owner"})
    if (
        r["kind"] == "machine"
        and conn.execute("SELECT 1 FROM printers WHERE model = ?", (machines.USER + str(pid),)).fetchone()
    ):
        raise HTTPException(409, {"code": "profile_in_use"})
    conn.execute("DELETE FROM user_profiles WHERE id = ?", (pid,))
    return {"ok": True}


@router.post("/import")
async def import_profiles(
    file: UploadFile = File(...), user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    content = await file.read(MAX_UPLOAD + 1)
    if len(content) > MAX_UPLOAD:
        raise HTTPException(413, {"code": "import_too_large"})
    try:
        items = await asyncio.to_thread(parse_upload, file.filename or "", content)  # zip of up to 20 MB
    except UserProfileError as e:
        raise HTTPException(400, {"code": str(e)}) from None
    imported, updated, skipped = [], [], []
    with transaction(conn):
        for it in items:
            if it.get("skip"):
                skipped.append({"name": it["name"], "reason": it["reason"]})
                continue
            old = row(
                conn.execute(
                    "SELECT id FROM user_profiles WHERE kind = ? AND name = ? AND user_id = ?",
                    (it["kind"], it["name"], user["id"]),
                )
            )
            if old:
                conn.execute(
                    "UPDATE user_profiles SET inherits = ?, data = ?, updated_at = ? WHERE id = ?",
                    (it["inherits"], json.dumps(it["data"]), _now(), old["id"]),
                )
                updated.append({"id": old["id"], "kind": it["kind"], "name": it["name"]})
            else:
                cur = conn.execute(
                    "INSERT INTO user_profiles(user_id, kind, name, inherits, data) VALUES (?,?,?,?,?)",
                    (user["id"], it["kind"], it["name"], it["inherits"], json.dumps(it["data"])),
                )
                imported.append({"id": cur.lastrowid, "kind": it["kind"], "name": it["name"]})
    return {"imported": imported, "updated": updated, "skipped": skipped}


# --- printer profiles ------------------------------------------------------------------------

FALLBACK_MACHINE = "MyKlipper 0.4 nozzle"


def _machine_base(inherits: str, nozzle: str | None = None) -> tuple[str, dict]:
    """System printer an imported printer profile builds on. Profiles exported from Orca inherit an
    instantiable printer ("Voron 2.4 350 0.4 nozzle"); a fully custom one may inherit a common template or
    nothing, then Orca's generic Klipper printer with the same nozzle is the base."""
    lib = slicer.library()
    for n in [inherits] if inherits else []:
        hit = lib.raw("machine", n)
        if hit and str(hit[1].get("instantiation", "true")) == "true":
            return n, lib.flat("machine", n, hit[0])
    want = f"MyKlipper {nozzle} nozzle" if nozzle else FALLBACK_MACHINE
    for n in (want, FALLBACK_MACHINE):
        if lib.raw("machine", n):
            base = lib.flat("machine", n)
            if inherits and lib.raw("machine", inherits):
                base.update(lib.flat("machine", inherits))  # template values (G-code, kinematics) on top
                base["name"] = n
            return n, base
    raise ProfileError(f"Profile missing: machine/{FALLBACK_MACHINE}")


def machine_model(pid: int) -> dict:
    """catalog.model() for `user:<pid>`."""
    conn = connect()
    try:
        r = row(conn.execute("SELECT * FROM user_profiles WHERE id = ? AND kind = 'machine'", (pid,)))
    finally:
        conn.close()
    if not r:
        raise KeyError(machines.USER + str(pid))
    data = json.loads(r["data"] or "{}")
    nozzle = first_value(data.get("nozzle_diameter"))
    try:
        base_name, base = _machine_base(r["inherits"], str(nozzle) if nozzle else None)
    except ProfileError:
        raise KeyError(machines.USER + str(pid)) from None
    flat = dict(base)
    for k, v in data.items():
        if k in MACHINE_BLOCKED or k in BLOCKED_KEYS:
            continue
        old = flat.get(k)
        if isinstance(old, list) and isinstance(v, str):
            v = [v]
        elif isinstance(old, str) and isinstance(v, list):
            if not v:
                continue
            v = v[0]
        flat[k] = v
    flat["name"] = base_name  # Orca checks compatible_printers against this name
    return machines.model_from_machine(slicer.library(), machines.USER + str(pid), base_name, flat, label=r["name"])


machines.user_resolver = machine_model
