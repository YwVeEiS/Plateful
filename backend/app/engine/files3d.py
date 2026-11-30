"""Modelldateien prüfen (STL, OBJ, 3MF, STEP) und 3MF-Projekte für die Engine vorbereiten."""
from __future__ import annotations

import json
import re
import struct
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

# STEP kann die Orca-CLI nicht lesen (nur STL, OBJ, AMF, 3MF)
EXTENSIONS = {".stl", ".3mf", ".obj"}
PROJECT_CFG = "Metadata/project_settings.config"
MODEL_CFG = "Metadata/model_settings.config"
RANGES_CFG = "Metadata/layer_config_ranges.xml"
ROOT_MODEL = "3D/3dmodel.model"
# Version der Analyse: bei Änderungen erhöhen, ältere Dateien werden beim Start neu analysiert
ANALYSIS_VERSION = 2
FILAMENT_INDEX_KEYS = ("solid_infill_filament", "sparse_infill_filament", "wall_filament",
                       "support_filament", "support_interface_filament")


class FileError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def analyze(path: Path, name: str) -> dict:
    """Was steckt in der Datei? Platten, Farben, eingebettetes Profil, Größe (für STL)."""
    ext = Path(name).suffix.lower()
    if ext not in EXTENSIONS:
        raise FileError("file_type")
    info: dict = {"v": ANALYSIS_VERSION, "type": ext.lstrip("."), "plates": [{"index": 1, "name": "", "objects": []}],
                  "filaments": [], "creator_settings": False, "creator_printer": None}
    if ext == ".stl":
        info["size_mm"] = stl_size(path)
        info["filaments"] = [{"color": None, "type": None}]
    elif ext == ".3mf":
        info.update(analyze_3mf(path))
    else:
        info["filaments"] = [{"color": None, "type": None}]
    return info


def stl_size(path: Path) -> list[float] | None:
    """Abmessungen einer STL (binär oder ASCII), ohne numpy."""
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
        with open(path, "r", errors="ignore") as fh:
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
                out["filaments"].append({
                    "color": colors[i] if i < len(colors) else None,
                    "type": types[i] if i < len(types) else None,
                    "id": ids[i] if i < len(ids) else None,
                })
            out["process_name"] = cfg.get("print_settings_id")
            out["layer_height"] = cfg.get("layer_height")
        else:
            out["filaments"] = [{"color": None, "type": None}]
        # Platten aus model_settings.config (Bambu Studio / Orca)
        plates = []
        if MODEL_CFG in names:
            try:
                root = ET.fromstring(z.read(MODEL_CFG))
                objects = {}
                for obj in root.findall("object"):
                    oname = next((m.get("value") for m in obj.findall("metadata") if m.get("key") == "name"), "")
                    objects[obj.get("id")] = oname
                uses = _object_filaments(z, root, len(out["filaments"]))
                # Filamente für Wände, Füllung, Stützen … aus den Projekteinstellungen (0 = Objekt-Filament)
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
                    objs = [objects.get(inst.find("metadata[@key='object_id']").get("value"), "")
                            for inst in plate.findall("model_instance")
                            if inst.find("metadata[@key='object_id']") is not None]
                    entry = {"index": idx, "name": meta.get("plater_name") or "", "objects": objs,
                             "thumbnail": f"Metadata/plate_{idx}.png" in names}
                    ids = [inst.find("metadata[@key='object_id']").get("value") for inst in plate.findall("model_instance")
                           if inst.find("metadata[@key='object_id']") is not None]
                    used: set[int] = set()
                    for oid in ids:
                        u = uses.get(oid)
                        if u is None:  # bemalt oder unbekannt: alle Filamente zeigen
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
    """Welche Filamente (0-basiert) nutzt jedes Objekt? Objekt-Filament, Teile, Modifier und Höhenbereiche.
    None = bemalt (Farben stecken in den Dreiecken), dann lässt sich das ohne Auswertung der Bemalung nicht sagen."""
    def ext(v) -> int | None:
        try:
            n = int(v)
        except (TypeError, ValueError):
            return None
        return n - 1 if 1 <= n <= n_fil else None

    # bemalte Objekte: Objekt im Hauptmodell, Netz direkt dort oder in 3D/Objects/*.model (Komponenten)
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
    """Projektwerte (project_settings.config) einer 3MF, leer wenn keine da sind."""
    with zipfile.ZipFile(src) as z:
        return dict(_cfg(z) or {})


# Filament-Werte ohne „filament_“ im Namen, die Bambu Studio je Filament und Düsenvariante speichert
_PER_FILAMENT = {"flush_volumes_vector", "long_retractions_when_ec", "retraction_distances_when_ec",
                 "volumetric_speed_coefficients", "override_process_overhang_speed", "nozzle_temperature",
                 "nozzle_temperature_initial_layer", "slow_down_min_speed"}


def grow_filaments(cfg: dict, total: int, skip: set[str], fil_keys: set[str] = frozenset(),
                   colors: list[str] | None = None) -> None:
    """Projekt auf `total` Filamente erweitern, sonst verwirft Orca beim Laden gemalte Flächen in Filamenten,
    die das Projekt nicht kennt (Snapmaker Orca 2.4.1). Listen mit einem Eintrag je Filament bekommen den letzten
    Wert dazu, Listen mit k Einträgen je Filament (Bambu: je Düsenvariante) den letzten Block, die Spülmatrix
    neue Zeilen und Spalten. Maschinenwerte (skip), die zufällig gleich lang sind, bleiben."""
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
                    m = v[blk * n * n:(blk + 1) * n * n]
                    for r in range(total):
                        for c in range(total):
                            out.append("0" if r == c else (m[r * n + c] if r < n and c < n else hi))
                cfg[k] = out
            continue
        if len(v) == n:
            cfg[k] = v + [v[-1]] * add
        elif len(v) % n == 0 and len(v) // n in (2, 3, 4) and (
                k.startswith("filament_") or k in fil_keys or k in _PER_FILAMENT):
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


def _num(x) -> bool:
    try:
        float(x)
        return True
    except (TypeError, ValueError):
        return False


def prepare_project(src: Path, dst: Path, overrides: dict | None = None,
                    grow: tuple | None = None) -> int:
    """Bambu-Studio-Projekt für Orca lesbar machen; optional Werte im Projekt setzen.

    Bambu Studio schreibt z. B. `wall_filament = 0` („Standard“), Orca erwartet ≥ 1.
    grow = (Anzahl, Maschinen-Schlüssel, Filament-Schlüssel, Farben): Projekt auf mehr Filamente erweitern
    (grow_filaments).
    Gibt die Anzahl der Filamente zurück.
    """
    with zipfile.ZipFile(src) as zin:
        cfg = _cfg(zin)
        n = len(cfg.get("filament_settings_id", []) or cfg.get("filament_colour", [])) if cfg else 1
        if cfg:
            for k in FILAMENT_INDEX_KEYS:
                if str(cfg.get(k, "1")) == "0":
                    cfg[k] = "1"
            cfg.pop("wipe_tower_filament", None)
            for k, v in (overrides or {}).items():
                cfg[k] = v
            if grow:
                grow_filaments(cfg, *grow)
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == PROJECT_CFG and cfg is not None:
                    data = json.dumps(cfg, indent=4).encode()
                zout.writestr(item, data)
    return max(n, 1)


# Orca meldet beim Laden: „Param values in 3mf/config error:“, dann je Wert „key: -1 not in range [0,2]“
_RANGE_ERR = re.compile(r"^\s*([A-Za-z0-9_]+): (\S+) not in range \[(-?[\d.]+),\s*(-?[\d.]+)\]", re.M)


def range_errors(logtext: str) -> dict[str, tuple[float, float]]:
    """Werte aus der Projektdatei, die Orca wegen ihres Bereichs ablehnt: {key: (min, max)}."""
    return {m[1]: (float(m[3]), float(m[4])) for m in _RANGE_ERR.finditer(logtext)}


def clamp_project(path: Path, ranges: dict[str, tuple[float, float]]) -> list[str]:
    """Abgelehnte Werte in der 3MF auf den nächsten erlaubten setzen (Datei wird ersetzt).

    Bambu Studio speichert z. B. `tree_support_wall_count = -1` („automatisch“), Orca erlaubt nur 0 bis 2.
    Gibt die geänderten Schlüssel zurück, leer wenn nichts zu ändern war.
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
    """Dateiname ohne Sonderzeichen, für Drucker (Klipper-Befehle, microSD)."""
    stem = Path(name).stem
    stem = re.sub(r"\.(gcode|3mf|stl|obj|step|stp)$", "", stem, flags=re.I)
    stem = stem.translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"}))
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")
    return (stem or "modell")[:limit]
