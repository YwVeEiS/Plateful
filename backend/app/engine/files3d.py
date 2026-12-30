"""Check model files (STL, OBJ, 3MF, STEP) and prepare 3MF projects for the engine."""

from __future__ import annotations

import json
import re
import struct
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from . import bedtemps

# The Orca CLI can't read STEP (only STL, OBJ, AMF, 3MF)
EXTENSIONS = {".stl", ".3mf", ".obj"}
PROJECT_CFG = "Metadata/project_settings.config"
MODEL_CFG = "Metadata/model_settings.config"
RANGES_CFG = "Metadata/layer_config_ranges.xml"
ROOT_MODEL = "3D/3dmodel.model"
# Version of the analysis: raise it on changes, older files are analysed again on start
ANALYSIS_VERSION = 2
FILAMENT_INDEX_KEYS = (
    "solid_infill_filament",
    "sparse_infill_filament",
    "wall_filament",
    "support_filament",
    "support_interface_filament",
)
# Orca wants ≥ 1 for these; for the supports 0 is fine there too ("default": the filament being printed, no
# extra filament change). 1 would print every support layer in filament 1, with a change and a purge each layer.
MIN_ONE_KEYS = ("solid_infill_filament", "sparse_infill_filament", "wall_filament")


class FileError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def analyze(path: Path, name: str) -> dict:
    """What's in the file? Plates, colours, embedded profile, size (for STL)."""
    ext = Path(name).suffix.lower()
    if ext not in EXTENSIONS:
        raise FileError("file_type")
    info: dict = {
        "v": ANALYSIS_VERSION,
        "type": ext.lstrip("."),
        "plates": [{"index": 1, "name": "", "objects": []}],
        "filaments": [],
        "creator_settings": False,
        "creator_printer": None,
    }
    if ext == ".stl":
        info["size_mm"] = stl_size(path)
        info["filaments"] = [{"color": None, "type": None}]
    elif ext == ".3mf":
        info.update(analyze_3mf(path))
    else:
        info["filaments"] = [{"color": None, "type": None}]
    return info


def stl_size(path: Path) -> list[float] | None:
    """Dimensions of an STL (binary or ASCII), without numpy."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(84)
            if len(head) < 84:
                return None
            n = struct.unpack("<I", head[80:84])[0]
            size = path.stat().st_size
            if size == 84 + n * 50 and n > 0:
                lo = [float("inf")] * 3
                hi = [float("-inf")] * 3
                rec = struct.Struct("<12x9f2x")
                data = fh.read(n * 50)
                for i in range(n):
                    v = rec.unpack_from(data, i * 50)
                    for j in range(3):
                        for k in (j, j + 3, j + 6):
                            if v[k] < lo[j]:
                                lo[j] = v[k]
                            if v[k] > hi[j]:
                                hi[j] = v[k]
                return [round(hi[j] - lo[j], 2) for j in range(3)]
        lo = [float("inf")] * 3
        hi = [float("-inf")] * 3
        with open(path, errors="ignore") as fh:
            for line in fh:
                line = line.strip()
                if line.startswith("vertex"):
                    p = [float(x) for x in line.split()[1:4]]
                    for j in range(3):
                        lo[j] = min(lo[j], p[j])
                        hi[j] = max(hi[j], p[j])
        if lo[0] == float("inf"):
            return None
        return [round(hi[j] - lo[j], 2) for j in range(3)]
    except (OSError, struct.error, ValueError):
        return None


def _cfg(z: zipfile.ZipFile) -> dict | None:
    if PROJECT_CFG not in z.namelist():
        return None
    try:
        return json.loads(z.read(PROJECT_CFG).decode("utf-8-sig"))
    except ValueError:
        return None


def analyze_3mf(path: Path) -> dict:
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise FileError("file_broken") from None
    with z:
        names = set(z.namelist())
        cfg = _cfg(z)
        out: dict = {"creator_settings": cfg is not None, "creator_printer": None, "filaments": [], "plates": []}
        if cfg:
            out["creator_printer"] = cfg.get("printer_model") or cfg.get("printer_settings_id")
            colors = cfg.get("filament_colour") or []
            types = cfg.get("filament_type") or []
            ids = cfg.get("filament_ids") or []
            for i in range(max(len(colors), len(types), 1)):
                out["filaments"].append(
                    {
                        "color": colors[i] if i < len(colors) else None,
                        "type": types[i] if i < len(types) else None,
                        "id": ids[i] if i < len(ids) else None,
                    }
                )
            out["process_name"] = cfg.get("print_settings_id")
            out["layer_height"] = cfg.get("layer_height")
        else:
            out["filaments"] = [{"color": None, "type": None}]
        # plates from model_settings.config (Bambu Studio / Orca)
        plates = []
        if MODEL_CFG in names:
            try:
                root = ET.fromstring(z.read(MODEL_CFG))
                objects = {}
                for obj in root.findall("object"):
                    oname = next((m.get("value") for m in obj.findall("metadata") if m.get("key") == "name"), "")
                    objects[obj.get("id")] = oname
                uses = _object_filaments(z, root, len(out["filaments"]))
                # Filaments for walls, infill, supports … from the project settings (0 = object filament)
                extra = set()
                for k in FILAMENT_INDEX_KEYS:
                    try:
                        n = int((cfg or {}).get(k) or 0)
                    except (TypeError, ValueError):
                        continue
                    if 1 <= n <= len(out["filaments"]):
                        extra.add(n - 1)
                for plate in root.findall("plate"):
                    meta = {m.get("key"): m.get("value") for m in plate.findall("metadata")}
                    idx = int(meta.get("plater_id") or len(plates) + 1)
                    objs = [
                        objects.get(inst.find("metadata[@key='object_id']").get("value"), "")
                        for inst in plate.findall("model_instance")
                        if inst.find("metadata[@key='object_id']") is not None
                    ]
                    entry = {
                        "index": idx,
                        "name": meta.get("plater_name") or "",
                        "objects": objs,
                        "thumbnail": f"Metadata/plate_{idx}.png" in names,
                    }
                    ids = [
                        inst.find("metadata[@key='object_id']").get("value")
                        for inst in plate.findall("model_instance")
                        if inst.find("metadata[@key='object_id']") is not None
                    ]
                    used: set[int] = set()
                    for oid in ids:
                        u = uses.get(oid)
                        if u is None:  # painted or unknown: show all filaments
                            used = None
                            break
                        used |= u
                    if used:
                        used |= extra
                        entry["filaments"] = sorted(used)
                    plates.append(entry)
            except ET.ParseError:
                plates = []
        out["plates"] = sorted(plates, key=lambda p: p["index"]) or [{"index": 1, "name": "", "objects": []}]
        out["has_paint"] = any(n.startswith("3D/Objects/") for n in names) and _has_paint(z)
        return out


def _painted(data: bytes) -> bool:
    return b"paint_color=" in data or b"mmu_segmentation=" in data


def _object_filaments(z: zipfile.ZipFile, cfg_root, n_fil: int) -> dict[str, set[int] | None]:
    """Which filaments (0-based) does each object use? Object filament, parts, modifiers and height ranges.
    None = painted (colours live in the triangles); then it can't be told without evaluating the painting."""

    def ext(v) -> int | None:
        try:
            n = int(v)
        except (TypeError, ValueError):
            return None
        return n - 1 if 1 <= n <= n_fil else None

    # painted objects: object in the main model, mesh right there or in 3D/Objects/*.model (components)
    painted: set[str] = set()
    names = set(z.namelist())
    if ROOT_MODEL in names:
        try:
            data = z.read(ROOT_MODEL)
            mroot = ET.fromstring(data)
            ns = mroot.tag.split("}")[0] + "}" if mroot.tag.startswith("{") else ""
            file_paint: dict[str, bool] = {}
            for obj in mroot.iter(f"{ns}object"):
                comps = obj.find(f"{ns}components")
                if comps is None:
                    mesh = obj.find(f"{ns}mesh")
                    if mesh is not None and _painted(ET.tostring(mesh)):
                        painted.add(obj.get("id"))
                    continue
                for c in comps:
                    path = next((v for k, v in c.attrib.items() if k.endswith("path")), None)
                    if not path:
                        continue
                    path = path.lstrip("/")
                    if path not in file_paint:
                        file_paint[path] = path in names and _painted(z.read(path))
                    if file_paint[path]:
                        painted.add(obj.get("id"))
        except (ET.ParseError, KeyError):
            return {}
    out: dict[str, set[int] | None] = {}
    for obj in cfg_root.findall("object"):
        oid = obj.get("id")
        if oid in painted:
            out[oid] = None
            continue
        meta = {m.get("key"): m.get("value") for m in obj.findall("metadata")}
        base = ext(meta.get("extruder", "1"))
        used = {base if base is not None else 0}
        for part in obj.findall("part"):
            pm = {m.get("key"): m.get("value") for m in part.findall("metadata")}
            if pm.get("subtype", part.get("subtype")) in ("negative_part", "support_blocker", "support_enforcer"):
                continue
            e = ext(pm.get("extruder"))
            if e is not None:
                used.add(e)
        out[oid] = used
    if RANGES_CFG in names:
        try:
            for obj in ET.fromstring(z.read(RANGES_CFG)).findall("object"):
                oid = obj.get("id")
                if out.get(oid) is None:
                    continue
                for opt in obj.iter("option"):
                    if opt.get("opt_key") == "extruder":
                        e = ext(opt.text)
                        if e is not None:
                            out[oid].add(e)
        except ET.ParseError:
            pass
    return out


def _has_paint(z: zipfile.ZipFile) -> bool:
    for n in z.namelist():
        if n.endswith(".model"):
            with z.open(n) as fh:
                chunk = fh.read(4_000_000)
                if b"paint_color=" in chunk or b"mmu_segmentation=" in chunk:
                    return True
    return False


def plate_thumbnail(path: Path, plate: int) -> bytes | None:
    try:
        with zipfile.ZipFile(path) as z:
            name = f"Metadata/plate_{plate}.png"
            return z.read(name) if name in z.namelist() else None
    except (zipfile.BadZipFile, KeyError, OSError):
        return None


def project_values(src: Path) -> dict:
    """Project values (project_settings.config) of a 3MF, empty if there are none."""
    with zipfile.ZipFile(src) as z:
        return dict(_cfg(z) or {})


# Filament values without "filament_" in the name that Bambu Studio stores per filament and nozzle variant
_PER_FILAMENT = {
    "flush_volumes_vector",
    "long_retractions_when_ec",
    "retraction_distances_when_ec",
    "volumetric_speed_coefficients",
    "override_process_overhang_speed",
    "nozzle_temperature",
    "nozzle_temperature_initial_layer",
    "slow_down_min_speed",
}


def grow_filaments(
    cfg: dict, total: int, skip: set[str], fil_keys: set[str] = frozenset(), colors: list[str] | None = None
) -> None:
    """Extend the project to `total` filaments, otherwise Orca drops painted areas in filaments
    the project doesn't know when loading (Snapmaker Orca 2.4.1). Lists with one entry per filament get the last
    value added, lists with k entries per filament (Bambu: per nozzle variant) the last block, the flush matrix
    new rows and columns. Machine values (skip) that happen to have the same length stay."""
    n = len(cfg.get("filament_settings_id", []) or cfg.get("filament_colour", []))
    if not n or total <= n:
        return
    add = total - n
    for k, v in list(cfg.items()):
        if k in skip or not isinstance(v, list) or not v:
            continue
        if k == "flush_volumes_matrix":
            if len(v) % (n * n) == 0:
                hi = str(max((float(x) for x in v if _num(x)), default=280.0)).removesuffix(".0")
                out = []
                for blk in range(len(v) // (n * n)):
                    m = v[blk * n * n : (blk + 1) * n * n]
                    for r in range(total):
                        for c in range(total):
                            out.append("0" if r == c else (m[r * n + c] if r < n and c < n else hi))
                cfg[k] = out
            continue
        if len(v) == n:
            cfg[k] = v + [v[-1]] * add
        elif (
            len(v) % n == 0
            and len(v) // n in (2, 3, 4)
            and (k.startswith("filament_") or k in fil_keys or k in _PER_FILAMENT)
        ):
            per = len(v) // n
            last = v[-per:]
            for i in range(n, total):
                cfg[k] = cfg[k] + ([str(i + 1)] * per if k == "filament_self_index" else last)
    cols = cfg.get("filament_colour")
    if isinstance(cols, list) and len(cols) == total:
        for i in range(n, total):
            c = (colors or [])[i] if i < len(colors or []) else ""
            if re.fullmatch(r"#[0-9A-Fa-f]{6}", c or ""):
                cols[i] = c


# Filament profile keys stored under another name in the project
_PROFILE_TO_PROJECT = {"filament_id": "filament_ids"}
# Bed keys of a filament profile (all plates Orca and Bambu Studio know)
_BED_KEYS = tuple(
    f"{p}_plate_temp{s}"
    for p in ("cool", "textured_cool", "supertack", "eng", "hot", "textured")
    for s in ("", "_initial_layer")
)


def swap_filament(cfg: dict, index: int, profile: dict, name: str = "") -> None:
    """Replace filament `index` of the project with the values of a filament profile (e.g. the project has
    PETG there, the printer holds PLA). The colour stays the project's. Bambu Studio stores some lists per
    filament and nozzle variant: `filament_self_index` says which entries belong to which filament."""
    n = len(cfg.get("filament_settings_id", []) or cfg.get("filament_colour", []))
    if not 0 <= index < n:
        return
    owner = cfg.get("filament_self_index")
    variants = [j for j, x in enumerate(owner) if str(x) == str(index + 1)] if isinstance(owner, list) else []
    values = dict(profile)
    # a filament of the same material elsewhere in the project: its bed temperatures for beds the profile lacks
    want = str(
        (profile.get("filament_type") or [""])[0]
        if isinstance(profile.get("filament_type"), list)
        else profile.get("filament_type") or ""
    ).upper()
    types = [str(x).upper() for x in cfg.get("filament_type") or []]
    twin = next((j for j, x in enumerate(types) if j != index and x == want), None) if want else None
    for k in _BED_KEYS:
        if k in values:
            continue
        cur = cfg.get(k)
        if twin is not None and isinstance(cur, list) and len(cur) == n:
            values[k] = [cur[twin]]
        elif (d := bedtemps.default(want, k)) is not None:
            values[k] = [d]  # Bambu's value for the material, not the old filament's
        elif bedtemps.known(want):
            values[k] = ["0"]  # Bambu marks the plate unsuitable: bedtemps.fill_project warns and picks a value
    for pk, val in values.items():
        k = _PROFILE_TO_PROJECT.get(pk, pk)
        cur = cfg.get(k)
        if (
            k in ("filament_colour", "filament_settings_id", "filament_self_index", "filament_extruder_variant")
            or not isinstance(cur, list)
            or not cur
        ):
            continue
        vals = [str(x) for x in val] if isinstance(val, list) else [str(val)]
        if not vals:
            continue
        if len(cur) == n:
            cur[index] = vals[0]
        elif variants and len(cur) == len(owner) and (k.startswith("filament_") or k in _PER_FILAMENT):
            for j in variants:
                cur[j] = vals[0]
    if name and isinstance(cfg.get("filament_settings_id"), list):
        cfg["filament_settings_id"][index] = name


def _num(x) -> bool:
    try:
        float(x)
        return True
    except (TypeError, ValueError):
        return False


def prepare_project(
    src: Path,
    dst: Path,
    overrides: dict | None = None,
    grow: tuple | None = None,
    swap: dict[int, tuple[str, dict]] | None = None,
    bed_unsuitable: list[int] | None = None,
) -> int:
    """Make a Bambu Studio project readable for Orca; optionally set values in the project.

    Bambu Studio writes e.g. `wall_filament = 0` ("default"), Orca expects ≥ 1 (except for the supports).
    grow = (count, machine keys, filament keys, colours): extend the project to more filaments
    (grow_filaments). swap = {index: (name, filament profile)}: put another filament into the project (swap_filament).
    With a plate in the overrides (`curr_bed_type`) every filament gets a bed temperature for it (engine/bedtemps.py);
    filaments the plate does not suit go into bed_unsuitable. Returns the number of filaments.
    """
    with zipfile.ZipFile(src) as zin:
        cfg = _cfg(zin)
        n = len(cfg.get("filament_settings_id", []) or cfg.get("filament_colour", [])) if cfg else 1
        if cfg:
            for k in MIN_ONE_KEYS:
                if str(cfg.get(k, "1")) == "0":
                    cfg[k] = "1"
            cfg.pop("wipe_tower_filament", None)
            for k, v in (overrides or {}).items():
                cfg[k] = v
            for i, (name, prof) in (swap or {}).items():
                swap_filament(cfg, i, prof, name)
            if grow:
                grow_filaments(cfg, *grow)
            if (overrides or {}).get("curr_bed_type"):
                bad = bedtemps.fill_project(cfg, overrides["curr_bed_type"])  # type: ignore[index]
                if bed_unsuitable is not None:
                    bed_unsuitable.extend(bad)
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == PROJECT_CFG and cfg is not None:
                    data = json.dumps(cfg, indent=4).encode()
                elif item.filename == ROOT_MODEL and cfg is None:
                    data = _drop_bambu_app(data)
                zout.writestr(item, data)
    return max(n, 1)


# Bambu Studio file without project settings (e.g. Orca's own test models): Orca 2.4.1 and 2.4.2 crash while slicing
# (segfault) as long as the model names Bambu Studio as the application
_BAMBU_APP = re.compile(rb'\s*<metadata name="Application">BambuStudio[^<]*</metadata>')


def _drop_bambu_app(data: bytes) -> bytes:
    head = data[:8192]
    new = _BAMBU_APP.sub(b"", head, count=1)
    return data if new == head else new + data[8192:]


# When loading, Orca reports "Param values in 3mf/config error:", then per value "key: -1 not in range [0,2]"
_RANGE_ERR = re.compile(r"^\s*([A-Za-z0-9_]+): (\S+) not in range \[(-?[\d.]+),\s*(-?[\d.]+)\]", re.M)


def range_errors(logtext: str) -> dict[str, tuple[float, float]]:
    """Values from the project file that Orca rejects because of their range: {key: (min, max)}."""
    return {m[1]: (float(m[3]), float(m[4])) for m in _RANGE_ERR.finditer(logtext)}


def clamp_project(path: Path, ranges: dict[str, tuple[float, float]]) -> list[str]:
    """Set rejected values in the 3MF to the nearest allowed one (the file is replaced).

    Bambu Studio stores e.g. `tree_support_wall_count = -1` ("automatic"), Orca only allows 0 to 2.
    Returns the changed keys, empty if there was nothing to change.
    """

    def fix(v, lo, hi):
        try:
            x = float(v)
        except (TypeError, ValueError):
            return v
        c = min(max(x, lo), hi)
        if c == x:
            return v
        return str(int(c)) if c.is_integer() else str(c)

    with zipfile.ZipFile(path) as zin:
        cfg = _cfg(zin)
        if not cfg:
            return []
        changed = []
        for k, (lo, hi) in ranges.items():
            if k not in cfg:
                continue
            old = cfg[k]
            new = [fix(x, lo, hi) for x in old] if isinstance(old, list) else fix(old, lo, hi)
            if new != old:
                cfg[k] = new
                changed.append(k)
        if not changed:
            return []
        tmp = path.with_name(path.name + ".tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == PROJECT_CFG:
                    data = json.dumps(cfg, indent=4).encode()
                zout.writestr(item, data)
    tmp.replace(path)
    return changed


def safe_stem(name: str, limit: int = 60) -> str:
    """File name without special characters, for printers (Klipper commands, microSD)."""
    stem = Path(name).stem
    stem = re.sub(r"\.(gcode|3mf|stl|obj|step|stp)$", "", stem, flags=re.I)
    stem = stem.translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"}))
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    return (stem or "modell")[:limit]
