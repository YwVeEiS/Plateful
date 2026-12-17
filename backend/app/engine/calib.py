"""Guided calibration (feature 3): test models, slicer overrides, G-code changes and the formulas.

Each test is one plate with Orca's own calibration models (read from the Orca installation next to its
profiles, like the test models in samples.py; a test is hidden when its model is missing):

- flow: `filament_flow/Orca-LinearFlow.3mf` (11 patches, −5 … +5 %) or `_fine` (16 patches, −4 … +3.5 %).
  Each patch prints with `print_flow_ratio = (cur + x) / cur` (Orca's linear mode), the best one gives
  `filament_flow_ratio = cur + x`.
- pa: `pressure_advance/tower_with_seam.stl` (a 70 × 70 × 60 mm box), scaled to one mm per step. After slicing
  a pressure advance command goes in at every layer change: `start + int(z) * step`.
- temp: `temperature_tower/temperature_tower.stl` (37 blocks of 10 mm, 350 °C at the bottom, −5 °C each).
  The blocks of the material's range are cut out, the temperature changes per block: `start − int(z / 10.001) * 5`.
- retract / retract_speed: `retraction/retraction_tower.stl` (two pillars on a 0.4 mm base, a notch every mm), cut
  to one mm per step. Orca slices it with a marker length (RETRACT_MARK, no wipe), afterwards every retraction
  of that length gets the length (or speed) of its height: `start + int(z − 0.4) * step`.
- mvs: a cylinder made here, printed as a spiral vase; afterwards the speed of every layer is set so that it
  extrudes `start + int(z) * step` mm³/s (Orca's max volumetric speed test). Result: the value −15 %.
- fit (K2): Orca's tolerance test `handy_models/OrcaToleranceTest.stl` (a bar with six hexagon holes, 0 … 0.4 mm
  clearance per side, and the hexagon pin printed in the loosest one). The user taps the tightest hole the pin
  still goes into. Result: the clearance per side as information per printer and material (calibration.py), a
  model can take it as `xy_hole_compensation` (files.prefs, only on request). No profile value.

The process overrides are the ones of Orca's GUI calibration (Plater.cpp, OrcaSlicer 2.3.1), the G-code
commands the ones of its GCodeWriter. Orca's CLI has no calibration mode, so Plateful does it here.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import zipfile
from pathlib import Path

from .. import config
from . import gcode, scene, sinking

KINDS = ("flow", "pa", "temp", "retract", "retract_speed", "mvs", "fit")
# recommended order (Orca, Ellis): temperature, flow, pressure advance, then retraction, then max volumetric speed;
# fit last (it measures the result of all the others)
ORDER = ("temp", "flow", "pa", "retract", "retract_speed", "mvs", "fit")
# offered, but not part of the "next test" path
OPTIONAL = ("retract_speed",)
# tests with one value per height (a tower to tap); flow is a plate of fields
TOWERS = ("pa", "temp", "retract", "retract_speed", "mvs")

FLOW_MODELS = {False: "filament_flow/Orca-LinearFlow.3mf", True: "filament_flow/Orca-LinearFlow_fine.3mf"}
PA_MODEL = "pressure_advance/tower_with_seam.stl"
TEMP_MODEL = "temperature_tower/temperature_tower.stl"
RETRACT_MODEL = "retraction/retraction_tower.stl"
FIT_MODEL = "OrcaToleranceTest.stl"   # in handy_models (config.ORCA_MODELS), like the test models

# the tolerance test: hexagon holes along x (centre in model coordinates, width across flats) and the clearance per
# side Orca writes next to each; the 6.0 mm pin stands in the last one. Bar: 58 × 14.4 × 6 mm.
FIT_HOLES = ((-27.305, 6.0, 0.0), (-18.375, 6.1, 0.05), (-9.275, 6.2, 0.1), (0.0, 6.4, 0.2), (9.51, 6.6, 0.3),
             (19.245, 6.8, 0.4))
FIT_SIZE = (57.94, 14.4)

# nozzle temperature span per material (hot → cold), 5 °C per block
TEMP_RANGES = {"PLA": (230, 190), "PETG": (260, 230), "ABS": (270, 240), "ASA": (270, 240), "TPU": (240, 210)}
TEMP_STEP = 5
TEMP_BLOCK = 10.0
TEMP_TOP = 350          # temperature of the tower's lowest block
TEMP_BLOCKS = 37

# pressure advance: direct drive / bowden (Orca's defaults for the tower)
PA_DEFAULTS = {False: (0.0, 0.1, 0.002), True: (0.0, 1.0, 0.02)}
PA_MAX_HEIGHT = 60      # the tower's height in mm (one mm per step)

# retraction: length per step (direct drive / bowden), speed in mm/s; one step per mm above the 0.4 mm base
RETRACT_BASE = 0.4
RETRACT_DEFAULTS = {False: (0.0, 2.0, 0.1), True: (1.0, 6.0, 0.2)}
RETRACT_MAX = {False: 4.0, True: 10.0}
RETRACT_SPEED = (10, 40, 2)    # start, end (at most the printer's E speed), step
RETRACT_MARK = 1.234           # length Orca slices with: only these moves are retractions of the test
RETRACT_MAX_STEPS = 60

# max volumetric speed (mm³/s) per material on a 0.4 mm nozzle: (start, end) and the upper limit the test may reach
# (scaled with the nozzle's area); 0.5 mm³/s per mm of height
MVS_RANGES = {"PLA": (10, 30, 40), "PETG": (6, 22, 30), "ABS": (8, 26, 35), "ASA": (8, 26, 35), "TPU": (2, 10, 15),
              "PC": (6, 20, 28), "PA": (6, 20, 28)}
MVS_OTHER = (6, 20, 28)
MVS_STEP = 0.5
MVS_MAX_HEIGHT = 80
MVS_MARGIN = 0.85              # the result: 15 % below the first height where the wall gets matte or holes
MVS_DIAMETER = 60.0            # the cylinder (spiral vase)
MVS_SEGMENTS = 120

# rough time and filament per test on a 0.4 mm nozzle (shown before slicing; the slice says exactly)
ESTIMATE = {"flow": (30, 15), "pa": (20, 12), "temp": (55, 17),  # measured on U1/P1S (default range)
            "retract": (12, 1), "retract_speed": (8, 1), "mvs": (15, 7),  # K1: U1/P1S slices, PLA
            "fit": (15, 3)}  # K2: U1/P1S slices, PLA

FLAVORS = ("klipper", "bambu", "marlin", "prusa", "reprap")


class CalibError(Exception):
    pass


def calib_dir() -> Path:
    return Path(config.ORCA_PROFILES).parent / "calib"


def models_dir() -> Path:
    """Orca's handy models (next to calib/, or where ORCA_MODELS says)."""
    return Path(os.environ.get("ORCA_MODELS") or calib_dir().parent / "handy_models")


def model_path(kind: str, fine: bool = False) -> Path:
    if kind == "fit":
        return models_dir() / FIT_MODEL
    rel = {"flow": FLOW_MODELS[bool(fine)], "pa": PA_MODEL, "temp": TEMP_MODEL, "retract": RETRACT_MODEL,
           "retract_speed": RETRACT_MODEL}.get(kind)
    if not rel:
        raise CalibError("calib_model_missing")
    return calib_dir() / rel


def available(kind: str) -> bool:
    if kind == "mvs":
        return True  # made here
    return model_path(kind).is_file()


# --- Printer → G-code flavor --------------------------------------------------------------

def flavor(m: dict, machine: dict | None = None) -> str:
    """How pressure advance is set: klipper, bambu (M900 … L1000 M10), marlin (M900), prusa (M572), reprap."""
    if m.get("protocol") == "bambu":
        return "bambu"
    if m.get("protocol") == "prusalink":
        return "prusa"
    fl = str(_first((machine or m.get("machine_flat") or {}).get("gcode_flavor")) or "").lower()
    if fl == "klipper" or m.get("protocol") == "moonraker":
        return "klipper"
    if fl == "reprapfirmware":
        return "reprap"
    return "marlin"


def is_bowden(machine: dict | None) -> bool:
    return "bowden" in str(_first((machine or {}).get("extruder_type")) or "").lower()


def _first(v):
    return v[0] if isinstance(v, list) and v else v


def _num(v, default: float) -> float:
    try:
        return float(str(_first(v)).rstrip("%"))
    except (TypeError, ValueError):
        return default


# --- Parameters --------------------------------------------------------------------------------

def temp_range(material: str) -> tuple[int, int]:
    from ..printers import slots  # late: printers pulls in httpx
    base = slots.base_material(material)
    if base in TEMP_RANGES:
        return TEMP_RANGES[base]
    lo, hi, _bed = slots.temps(base)
    return int(hi // 5 * 5), int(math.ceil(lo / 5) * 5)


def mvs_range(material: str, nozzle: float = 0.4) -> tuple[float, float, float]:
    """(start, end, limit) in mm³/s for the material, scaled with the nozzle's area (0.4 mm = 1)."""
    from ..printers import slots  # late: printers pulls in httpx
    base = slots.base_material(material)
    start, end, limit = MVS_RANGES.get(base, MVS_OTHER)
    f = round((nozzle / 0.4) ** 2, 4) if nozzle > 0 else 1.0
    half = lambda v: math.floor(v * f * 2) / 2  # noqa: E731  (0.5 mm³/s steps)
    return half(start), half(end), half(limit)


def default_params(kind: str, material: str, bowden: bool = False, ctx: dict | None = None) -> dict:
    """ctx: what the printer and profile say ("nozzle", "max_e": the printer's E speed in mm/s)."""
    ctx = ctx or {}
    if kind == "flow":
        return {"fine": False}
    if kind == "fit":
        return {}  # nothing to adjust
    if kind == "pa":
        start, end, step = PA_DEFAULTS[bool(bowden)]
        return {"start": start, "end": end, "step": step}
    if kind == "retract":
        start, end, step = RETRACT_DEFAULTS[bool(bowden)]
        return {"start": start, "end": end, "step": step}
    if kind == "retract_speed":
        start, end, step = RETRACT_SPEED
        max_e = float(ctx.get("max_e") or 0)
        if max_e >= start + step:
            end = min(end, int(max_e))
        return {"start": start, "end": end, "step": step}
    if kind == "mvs":
        start, end, _limit = mvs_range(material, float(ctx.get("nozzle") or 0.4))
        return {"start": start, "end": end, "step": MVS_STEP}
    start, end = temp_range(material)
    return {"start": start, "end": end}


def _range(p: dict, raw: dict, digits: int) -> None:
    for k in ("start", "end", "step"):
        if raw.get(k) is not None:
            p[k] = round(float(raw[k]), digits)


def steps(p: dict) -> int:
    """Number of values from start to end (both included)."""
    return int(math.ceil(round((p["end"] - p["start"]) / p["step"], 6))) + 1


def clean_params(kind: str, raw: dict | None, material: str, bowden: bool = False, ctx: dict | None = None) -> dict:
    """Check the adjustable range ("More" → "Adjust"); anything missing comes from the defaults."""
    p = default_params(kind, material, bowden, ctx)
    raw = raw or {}
    ctx = ctx or {}
    try:
        if kind == "flow":
            p["fine"] = bool(raw.get("fine", p["fine"]))
        elif kind == "fit":
            pass
        elif kind == "pa":
            _range(p, raw, 4)
            if not (0 <= p["start"] < p["end"] <= 2 and 0.0005 <= p["step"] <= 0.1):
                raise CalibError("calib_range")
            if pa_height(p) > PA_MAX_HEIGHT:
                raise CalibError("calib_range")
        elif kind == "retract":
            _range(p, raw, 3)
            if not (0 <= p["start"] < p["end"] <= RETRACT_MAX[bool(bowden)] and 0.02 <= p["step"] <= 1):
                raise CalibError("calib_range")
            if steps(p) > RETRACT_MAX_STEPS:
                raise CalibError("calib_range")
        elif kind == "retract_speed":
            _range(p, raw, 1)
            max_e = float(ctx.get("max_e") or 0) or 100
            if not (5 <= p["start"] < p["end"] <= max(max_e, p["start"] + 1) and 0.5 <= p["step"] <= 20):
                raise CalibError("calib_range")
            if steps(p) > RETRACT_MAX_STEPS:
                raise CalibError("calib_range")
        elif kind == "mvs":
            _range(p, raw, 2)
            _s, _e, limit = mvs_range(material, float(ctx.get("nozzle") or 0.4))
            # the upper limit protects the nozzle (a clog), the height the print
            if not (0.5 <= p["start"] < p["end"] <= limit and 0.1 <= p["step"] <= 5):
                raise CalibError("calib_range")
            if steps(p) > MVS_MAX_HEIGHT:
                raise CalibError("calib_range")
        else:
            for k in ("start", "end"):
                if raw.get(k) is not None:
                    p[k] = int(round(float(raw[k]) / TEMP_STEP) * TEMP_STEP)
            lowest = TEMP_TOP - TEMP_STEP * (TEMP_BLOCKS - 1)
            if not (lowest <= p["end"] < p["start"] <= TEMP_TOP) or p["start"] - p["end"] > 80:
                raise CalibError("calib_range")
    except (TypeError, ValueError):
        raise CalibError("calib_range") from None
    return p


def pa_height(p: dict) -> int:
    """Tower height in mm: one mm per step (as Orca: ceil((end − start) / step) + 1)."""
    return int(math.ceil(round((p["end"] - p["start"]) / p["step"], 6))) + 1


def temp_blocks(p: dict) -> int:
    return (p["start"] - p["end"]) // TEMP_STEP + 1


def mvs_layer(machine: dict) -> tuple[float, float]:
    """Spiral vase of the max volumetric speed test: (layer height, line width) as Orca (0.8 and 1.75 × nozzle),
    the layer height within the printer's limit."""
    nozzle = _num(machine.get("nozzle_diameter"), 0.4)
    lh = nozzle * 0.8
    top = _num(machine.get("max_layer_height"), 0)
    if top > 0:
        lh = min(lh, top)
    return round(lh, 3), round(nozzle * 1.75, 3)


def prepare(kind: str, p: dict, machine: dict, fil: dict) -> dict:
    """Values the slice needs besides the range (kept with the test, not adjustable):
    retract_speed: the current retraction length; mvs: layer height, line width and flow ratio."""
    p = dict(p)
    if kind == "retract_speed":
        own = _num(fil.get("filament_retraction_length"), -1)
        p["length"] = round(own if own >= 0 else _num(machine.get("retraction_length"), 0.8), 3)
    elif kind == "mvs":
        p["lh"], p["lw"] = mvs_layer(machine)
        p["flow"] = round(_num(fil.get("filament_flow_ratio"), 1.0) or 1.0, 4)
    return p


def context(machine: dict) -> dict:
    """What the defaults and limits depend on: nozzle and the printer's extruder speed (mm/s)."""
    return {"nozzle": _num(machine.get("nozzle_diameter"), 0.4), "max_e": _num(machine.get("machine_max_speed_e"), 0)}


# --- Writing the test plate -------------------------------------------------------------------

_CT = ('<?xml version="1.0" encoding="UTF-8"?>'
       '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
       '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
       '<Default Extension="png" ContentType="image/png"/></Types>')
_RELS = ('<?xml version="1.0" encoding="UTF-8"?>'
         '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
         'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
_OBJECT = re.compile(r'<object\b[^>]*\bid="(\d+)"[^>]*\bname="([^"]*)"[^>]*>(.*?)</object>', re.S)
_VERTEX = re.compile(r'<vertex\s+x="([^"]+)"\s+y="([^"]+)"\s+z="([^"]+)"')
_ITEM = re.compile(r'<item\b[^>]*?/>')


def bed_center(machine: dict) -> tuple[float, float]:
    pts = []
    for p in machine.get("printable_area") or ["0x0", "256x256"]:
        try:
            x, y = str(p).split("x")
            pts.append((float(x), float(y)))
        except ValueError:
            continue
    if not pts:
        return 128.0, 128.0
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def _write(dst: Path, model: str, extra: dict[str, bytes] | None = None) -> None:
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _CT)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("3D/3dmodel.model", model)
        for k, v in (extra or {}).items():
            z.writestr(k, v)


def _model_xml(resources: str, items: str) -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
            'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
            f'<resources>{resources}</resources><build>{items}</build></model>')


def flow_offset(name: str) -> float | None:
    """Orca's patch name "flowrate_m0.015" → −0.015."""
    if not name.startswith("flowrate_"):
        return None
    s = name[len("flowrate_"):]
    if s.startswith("m"):
        s = "-" + s[1:]
    try:
        return float(s)
    except ValueError:
        return None


def build_flow(dst: Path, center: tuple[float, float], fine: bool = False, nozzle: float = 0.4) -> dict:
    """Flow patches, centred on the bed. → layout: fields with number, offset and outline (bed coordinates)."""
    src = model_path("flow", fine)
    with zipfile.ZipFile(src) as z:
        text = z.read("3D/3dmodel.model").decode("utf-8")
        thumb = z.read("Metadata/thumbnail.png") if "Metadata/thumbnail.png" in z.namelist() else None
    objs = []
    for m in _OBJECT.finditer(text):
        x = flow_offset(m[2])
        vs = [(float(a), float(b)) for a, b, _c in _VERTEX.findall(m[3])]
        if x is None or not vs:
            continue
        xs, ys = [v[0] for v in vs], [v[1] for v in vs]
        objs.append({"id": m[1], "name": m[2], "offset": round(x, 4), "box": [min(xs), min(ys), max(xs), max(ys)]})
    if not objs:
        raise CalibError("calib_model_missing")
    # model made for a 0.4 nozzle: Orca scales the height to 10 layers (and larger nozzles also in x/y)
    lh = nozzle / 2
    zs = (10 * lh) / 2
    xys = nozzle / 0.6 if nozzle / 0.6 > 1.2 else 1.0
    x0 = min(o["box"][0] for o in objs) * xys
    x1 = max(o["box"][2] for o in objs) * xys
    y0 = min(o["box"][1] for o in objs) * xys
    y1 = max(o["box"][3] for o in objs) * xys
    dx, dy = center[0] - (x0 + x1) / 2, center[1] - (y0 + y1) / 2
    tf = f"{xys:g} 0 0 0 {xys:g} 0 0 0 {zs:g} {dx:.4f} {dy:.4f} 0"
    items = "".join(f'<item objectid="{o["id"]}" transform="{tf}"/>' for o in objs)
    # the objects as they are, the build replaced (Orca's file has no transforms)
    model = _ITEM.sub("", text)
    model = re.sub(r"<build\b[^>]*>\s*</build>", f"<build>{items}</build>", model, flags=re.S)
    if items not in model:
        model = re.sub(r"<build\b[^>]*/>", f"<build>{items}</build>", model)
    _write(dst, model, {"Metadata/thumbnail.png": thumb} if thumb else None)
    # numbers as seen from the top: back row first, left to right
    for o in objs:
        b = o["box"]
        o["box"] = [round(b[0] * xys + dx, 1), round(b[1] * xys + dy, 1), round(b[2] * xys + dx, 1),
                    round(b[3] * xys + dy, 1)]
    objs.sort(key=lambda o: (-round(o["box"][3]), o["box"][0]))
    fields = [{"n": i + 1, "id": o["id"], "name": o["name"], "offset": o["offset"], "box": o["box"]}
              for i, o in enumerate(objs)]
    return {"fields": fields, "bed_box": [round(x0 + dx, 1), round(y0 + dy, 1), round(x1 + dx, 1), round(y1 + dy, 1)]}


def _mesh(path: Path) -> str:
    verts, tris = scene.read_mesh(path)
    vx = "".join(f'<vertex x="{x:.6g}" y="{y:.6g}" z="{z:.6g}"/>' for x, y, z in verts)
    tx = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in tris)
    return f"<mesh><vertices>{vx}</vertices><triangles>{tx}</triangles></mesh>"


def cut_mesh(mesh: str, z_lo: float, z_hi: float) -> str:
    """Keep the part between z_lo and z_hi: everything below z_lo and above z_hi is pressed flat onto the plane
    (engine/sinking.py), so the mesh stays closed and no layer cuts the flat sheets."""
    up = sinking.flatten_mesh(mesh, [1, 0, 0, 0, 1, 0, 0, 0, -1, 0, 0, z_hi])  # world z = z_hi − z
    mesh = up or mesh
    low = sinking.flatten_mesh(mesh, [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, -z_lo])
    return low or mesh


def build_pa(dst: Path, center: tuple[float, float], p: dict) -> dict:
    """PA tower, one mm per step. → layout: bands with height and value."""
    src = model_path("pa")
    mesh = _mesh(src)
    zs_ = [float(c) for _a, _b, c in _VERTEX.findall(mesh)]
    xs = [float(a) for a, _b, _c in _VERTEX.findall(mesh)]
    ys = [float(b) for _a, b, _c in _VERTEX.findall(mesh)]
    h = pa_height(p)
    sz = h / (max(zs_) - min(zs_))
    dx, dy = center[0] - (min(xs) + max(xs)) / 2, center[1] - (min(ys) + max(ys)) / 2
    tf = f"1 0 0 0 1 0 0 0 {sz:.6g} {dx:.4f} {dy:.4f} {-min(zs_) * sz:.4f}"
    model = _model_xml(f'<object id="1" name="PA tower" type="model">{mesh}</object>',
                       f'<item objectid="1" transform="{tf}"/>')
    _write(dst, model)
    bands = [{"n": k + 1, "z0": k, "z1": k + 1, "value": round(p["start"] + k * p["step"], 4)} for k in range(h)]
    return {"bands": bands, "height": h, "size": [round(max(xs) - min(xs), 1), round(max(ys) - min(ys), 1)]}


def build_temp(dst: Path, center: tuple[float, float], p: dict) -> dict:
    """Temperature tower cut to the blocks of the range. → layout: bands (one per block) with temperature."""
    src = model_path("temp")
    first = (TEMP_TOP - p["start"]) // TEMP_STEP          # block of the start temperature
    n = temp_blocks(p)
    z_lo, z_hi = first * TEMP_BLOCK, (first + n) * TEMP_BLOCK
    mesh = cut_mesh(_mesh(src), z_lo, z_hi)
    xs = [float(a) for a, _b, _c in _VERTEX.findall(mesh)]
    ys = [float(b) for _a, b, _c in _VERTEX.findall(mesh)]
    dx, dy = center[0] - (min(xs) + max(xs)) / 2, center[1] - (min(ys) + max(ys)) / 2
    tf = f"1 0 0 0 1 0 0 0 1 {dx:.4f} {dy:.4f} {-z_lo:.4f}"
    model = _model_xml(f'<object id="1" name="Temperature tower" type="model">{mesh}</object>',
                       f'<item objectid="1" transform="{tf}"/>')
    _write(dst, model)
    bands = [{"n": k + 1, "z0": k * TEMP_BLOCK, "z1": (k + 1) * TEMP_BLOCK, "value": p["start"] - k * TEMP_STEP}
             for k in range(n)]
    return {"bands": bands, "height": n * TEMP_BLOCK, "size": [round(max(xs) - min(xs), 1), round(max(ys) - min(ys), 1)]}


def retract_height(p: dict) -> float:
    """Tower height: the base plus one mm per value (as Orca: 1.4 + (end − start) / step)."""
    return RETRACT_BASE + steps(p)


def build_retract(dst: Path, center: tuple[float, float], p: dict) -> dict:
    """Retraction tower cut to the range. → layout: bands (one per mm above the base) with length or speed."""
    h = retract_height(p)
    mesh = cut_mesh(_mesh(model_path("retract")), 0, h)
    xs = [float(a) for a, _b, _c in _VERTEX.findall(mesh)]
    ys = [float(b) for _a, b, _c in _VERTEX.findall(mesh)]
    zs = [float(c) for _a, _b, c in _VERTEX.findall(mesh)]
    dx, dy = center[0] - (min(xs) + max(xs)) / 2, center[1] - (min(ys) + max(ys)) / 2
    tf = f"1 0 0 0 1 0 0 0 1 {dx:.4f} {dy:.4f} {-min(zs):.4f}"
    model = _model_xml(f'<object id="1" name="Retraction tower" type="model">{mesh}</object>',
                       f'<item objectid="1" transform="{tf}"/>')
    _write(dst, model)
    n = steps(p)
    digits = 3 if "step" in p and p["step"] < 1 else 1
    bands = [{"n": k + 1, "z0": round(RETRACT_BASE + k, 1), "z1": round(RETRACT_BASE + k + 1, 1),
              "value": round(min(p["start"] + k * p["step"], p["end"]), digits)} for k in range(n)]
    return {"bands": bands, "height": round(h, 1), "size": [round(max(xs) - min(xs), 1), round(max(ys) - min(ys), 1)]}


def cylinder_mesh(d: float, h: float, segments: int = MVS_SEGMENTS) -> str:
    """Closed cylinder around (0, 0), from z 0 to h (outward normals)."""
    r = d / 2
    ring = [(r * math.cos(2 * math.pi * i / segments), r * math.sin(2 * math.pi * i / segments))
            for i in range(segments)]
    verts = [(x, y, 0.0) for x, y in ring] + [(x, y, h) for x, y in ring] + [(0.0, 0.0, 0.0), (0.0, 0.0, h)]
    cb, ct = 2 * segments, 2 * segments + 1
    tris = []
    for i in range(segments):
        j = (i + 1) % segments
        tris += [(i, j, segments + j), (i, segments + j, segments + i), (cb, j, i), (ct, segments + i, segments + j)]
    vx = "".join(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in verts)
    tx = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in tris)
    return f"<mesh><vertices>{vx}</vertices><triangles>{tx}</triangles></mesh>"


def build_mvs(dst: Path, center: tuple[float, float], p: dict) -> dict:
    """Cylinder for the spiral vase, one mm per step. → layout: bands with mm³/s."""
    n = steps(p)
    mesh = cylinder_mesh(MVS_DIAMETER, n)
    tf = f"1 0 0 0 1 0 0 0 1 {center[0]:.4f} {center[1]:.4f} 0"
    model = _model_xml(f'<object id="1" name="Max volumetric speed" type="model">{mesh}</object>',
                       f'<item objectid="1" transform="{tf}"/>')
    _write(dst, model)
    bands = [{"n": k + 1, "z0": k, "z1": k + 1, "value": round(min(p["start"] + k * p["step"], p["end"]), 2)}
             for k in range(n)]
    return {"bands": bands, "height": n, "size": [MVS_DIAMETER, MVS_DIAMETER]}


def build_fit(dst: Path, center: tuple[float, float]) -> dict:
    """Orca's tolerance test as it is, centred. → layout: holes (number, clearance, centre and width across flats
    in model coordinates, as the drawing shows them) and the bar."""
    mesh = _mesh(model_path("fit"))
    xs = [float(a) for a, _b, _c in _VERTEX.findall(mesh)]
    ys = [float(b) for _a, b, _c in _VERTEX.findall(mesh)]
    zs = [float(c) for _a, _b, c in _VERTEX.findall(mesh)]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    if abs(w - FIT_SIZE[0]) > 0.5 or abs(h - FIT_SIZE[1]) > 0.5:
        raise CalibError("calib_model_missing")  # another model than the one the holes were measured on
    dx, dy = center[0] - (min(xs) + max(xs)) / 2, center[1] - (min(ys) + max(ys)) / 2
    tf = f"1 0 0 0 1 0 0 0 1 {dx:.4f} {dy:.4f} {-min(zs):.4f}"
    model = _model_xml(f'<object id="1" name="Tolerance test" type="model">{mesh}</object>',
                       f'<item objectid="1" transform="{tf}"/>')
    _write(dst, model)
    holes = [{"n": i + 1, "clearance": c, "x": round(x - min(xs), 2), "y": round(-min(ys), 2), "af": af}
             for i, (x, af, c) in enumerate(FIT_HOLES)]
    return {"holes": holes, "bar": [round(w, 2), round(h, 2)], "pin": len(FIT_HOLES)}


def build(kind: str, dst: Path, machine: dict, p: dict) -> dict:
    center = bed_center(machine)
    if kind == "fit":
        return build_fit(dst, center)
    if kind == "flow":
        return build_flow(dst, center, p.get("fine", False), _num(machine.get("nozzle_diameter"), 0.4))
    if kind == "pa":
        return build_pa(dst, center, p)
    if kind in ("retract", "retract_speed"):
        return build_retract(dst, center, p)
    if kind == "mvs":
        return build_mvs(dst, center, p)
    return build_temp(dst, center, p)


# --- Slicer overrides --------------------------------------------------------------------------

def _set(d: dict, key: str, value) -> None:
    """Set a value; lists (per filament / per extruder) get it in every entry."""
    value = str(value)
    old = d.get(key)
    d[key] = [value] * len(old) if isinstance(old, list) and old else value


def _flow_mm3_per_mm(width: float, height: float) -> float:
    """Orca's Flow::mm3_per_mm: rectangle with round ends."""
    return height * (width - height * (1 - 0.25 * math.pi))


FLOW_PROCESS = {
    "wall_loops": 1, "only_one_wall_top": 1, "thick_internal_bridges": 0, "enable_extra_bridge_layer": "disabled",
    "internal_bridge_density": "100%", "sparse_infill_density": "35%", "min_width_top_surface": "100%",
    "bottom_shell_layers": 2, "top_shell_layers": 5, "top_shell_thickness": 0, "bottom_shell_thickness": 0,
    "detect_thin_wall": 1, "filter_out_gap_fill": 0, "sparse_infill_pattern": "zig-zag",
    "top_surface_pattern": "archimedeanchords", "top_solid_infill_flow_ratio": 1, "infill_direction": 45,
    "solid_infill_direction": 135, "align_infill_direction_to_model": 1, "ironing_type": "no ironing",
    "seam_slope_type": "none", "gap_fill_target": "nowhere", "max_volumetric_extrusion_rate_slope": 0,
    "calib_flowrate_topinfill_special_order": 1, "alternate_extra_wall": 0, "reduce_crossing_wall": 1,
}
PA_PROCESS = {
    "alternate_extra_wall": 0, "seam_position": "back", "wall_loops": 2, "top_shell_layers": 0,
    "bottom_shell_layers": 0, "sparse_infill_density": "0%", "brim_type": "brim_ears", "brim_object_gap": 0,
    "brim_ears_max_angle": 135, "brim_width": 6, "seam_slope_type": "none", "max_volumetric_extrusion_rate_slope": 0,
}
RETRACT_PROCESS = {
    "wall_loops": 2, "top_shell_layers": 0, "bottom_shell_layers": 3, "sparse_infill_density": "0%",
    "alternate_extra_wall": 0, "seam_slope_type": "none",
}
MVS_PROCESS = {
    "wall_loops": 1, "top_shell_layers": 0, "bottom_shell_layers": 1, "sparse_infill_density": "0%",
    "spiral_mode": 1, "enable_overhang_speed": 0, "overhang_reverse": 0, "brim_type": "outer_and_inner",
    "brim_width": 3, "brim_object_gap": 0, "seam_slope_type": "none", "max_volumetric_extrusion_rate_slope": 0,
    "alternate_extra_wall": 0,
}
# the fit test measures holes as they come out: no compensation of the profile (a model gets its own value)
FIT_PROCESS = {"xy_hole_compensation": 0, "xy_contour_compensation": 0, "brim_type": "no_brim"}
TEMP_PROCESS = {
    "brim_type": "outer_only", "brim_width": 5, "brim_object_gap": 0, "alternate_extra_wall": 0,
    "seam_slope_type": "none",
}


def apply(calib: dict, inp: Path, process: dict, fils: list[dict], machine: dict) -> None:
    """Put the test's settings into the profiles before slicing (and per patch into the flow plate).
    calib: {"kind", "params", "base": {"flow": …}}."""
    kind = calib["kind"]
    p = calib.get("params") or {}
    nozzle = _num(machine.get("nozzle_diameter"), 0.4)
    fil = fils[0] if fils else {}
    if kind == "flow":
        lh = nozzle / 2
        for k, v in FLOW_PROCESS.items():
            _set(process, k, v)
        _set(process, "layer_height", f"{lh:g}")
        _set(process, "initial_layer_print_height", f"{lh:g}")
        width = round(nozzle * 1.2, 3)
        _set(process, "top_surface_line_width", f"{width:g}")
        _set(process, "internal_solid_infill_line_width", f"{width:g}")
        cur = _num(fil.get("filament_flow_ratio"), 1.0) or 1.0
        mvs = _num(fil.get("filament_max_volumetric_speed"), 0)
        if mvs > 0:
            limit = mvs / (_flow_mm3_per_mm(width, lh) * (cur + (0.035 if p.get("fine") else 0.05)) / cur)
            for k in ("internal_solid_infill_speed", "top_surface_speed"):
                _set(process, k, math.floor(min(_num(process.get(k), limit), limit)))
        flow_ratios(inp, cur)
    elif kind == "pa":
        for k, v in PA_PROCESS.items():
            _set(process, k, v)
        for f in fils:
            _set(f, "slow_down_layer_time", 1)
            # Orca writes no pressure advance of its own: the tower's commands are the only ones
            _set(f, "enable_pressure_advance", 0)
            _set(f, "adaptive_pressure_advance", 0)
        lw = _num(process.get("outer_wall_line_width"), 0) or _num(process.get("line_width"), 0) or nozzle * 1.125
        lh = _num(process.get("layer_height"), 0.2)
        mvs = _num(fil.get("filament_max_volumetric_speed"), 0)
        speed = max(100.0, _num(process.get("outer_wall_speed"), 100))
        if mvs > 0:
            speed = min(speed, mvs / _flow_mm3_per_mm(lw, lh))
        for k in ("outer_wall_speed", "inner_wall_speed"):
            _set(process, k, math.floor(speed))
    elif kind in ("retract", "retract_speed"):
        for k, v in RETRACT_PROCESS.items():
            _set(process, k, v)
        lh = round(nozzle / 2, 3)
        _set(process, "layer_height", f"{lh:g}")
        _set(process, "initial_layer_print_height", f"{lh:g}")
        for f in fils:
            # every retraction of the test is a plain "G1 E-1.234" (no wipe, no extra on restart), postprocess()
            # gives each the length or speed of its height; the printer itself is not changed
            _set(f, "filament_retraction_length", RETRACT_MARK)
            _set(f, "filament_wipe", 0)
            _set(f, "filament_retract_before_wipe", "100%")
            _set(f, "filament_retract_restart_extra", 0)
    elif kind == "mvs":
        for k, v in MVS_PROCESS.items():
            _set(process, k, v)
        lh, lw = p.get("lh") or mvs_layer(machine)[0], p.get("lw") or mvs_layer(machine)[1]
        _set(process, "layer_height", f"{lh:g}")
        _set(process, "initial_layer_print_height", f"{lh:g}")
        _set(process, "outer_wall_line_width", f"{lw:g}")
        _set(process, "outer_wall_speed", 50)  # replaced per layer after slicing
        for f in fils:
            _set(f, "filament_max_volumetric_speed", 200)  # Orca must not slow down the vase on its own
            _set(f, "slow_down_layer_time", 0)
    elif kind == "fit":
        for k, v in FIT_PROCESS.items():
            _set(process, k, v)
    elif kind == "temp":
        for k, v in TEMP_PROCESS.items():
            _set(process, k, v)
        for f in fils:
            _set(f, "nozzle_temperature", p["start"])
            _set(f, "nozzle_temperature_initial_layer", p["start"])


def flow_ratios(inp: Path, cur: float) -> None:
    """Write `print_flow_ratio` per patch into the plate's Metadata/model_settings.config."""
    with zipfile.ZipFile(inp) as z:
        text = z.read("3D/3dmodel.model").decode("utf-8")
    blocks = []
    for m in _OBJECT.finditer(text):
        x = flow_offset(m[2])
        if x is None:
            continue
        ratio = (cur + x) / cur
        name = re.sub(r'[<>&"]', "", m[2])
        blocks.append(
            f'  <object id="{m[1]}">\n    <metadata key="name" value="{name}"/>\n'
            f'    <metadata key="extruder" value="1"/>\n'
            f'    <metadata key="print_flow_ratio" value="{ratio:.6f}"/>\n'
            f'    <part id="1" subtype="normal_part">\n      <metadata key="name" value="{name}"/>\n'
            '      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n    </part>\n  </object>\n')
    cfg = ('<?xml version="1.0" encoding="UTF-8"?>\n<config>\n' + "".join(blocks)
           + '  <plate>\n    <metadata key="plater_id" value="1"/>\n  </plate>\n  <assemble>\n  </assemble>\n</config>\n')
    tmp = inp.with_suffix(".calib.3mf")
    gcode.rewrite_3mf(inp, tmp, {"Metadata/model_settings.config": cfg.encode()})
    tmp.replace(inp)


# --- G-code after slicing ------------------------------------------------------------------------

def pa_command(fl: str, value: float) -> str:
    v = f"{value:.4f}".rstrip("0").rstrip(".") if value else "0"
    if fl == "bambu":
        return f"M900 K{v} L1000 M10 ; Plateful calibration: pressure advance"
    if fl == "klipper":
        return f"SET_PRESSURE_ADVANCE ADVANCE={v} ; Plateful calibration: pressure advance"
    if fl in ("prusa", "reprap"):
        return f"M572 S{v} ; Plateful calibration: pressure advance"
    return f"M900 K{v} ; Plateful calibration: pressure advance"


def temp_command(value: int) -> str:
    return f"M104 S{int(value)} ; Plateful calibration: nozzle temperature"


def value_at(kind: str, p: dict, z: float) -> float | int:
    """Value at layer height z (as Orca's calibration modes), the top layer stays in the last band."""
    if kind == "pa":
        return round(p["start"] + min(int(z + 1e-6), pa_height(p) - 1) * p["step"], 4)
    if kind in ("retract", "retract_speed"):
        # the layer ending exactly at a notch (1.4, 2.4, …) still belongs to the band below
        k = min(max(math.ceil(z - RETRACT_BASE - 1e-6) - 1, 0), steps(p) - 1)
        return round(min(p["start"] + k * p["step"], p["end"]), 3)
    if kind == "mvs":
        k = min(max(math.ceil(z - 1e-6) - 1, 0), steps(p) - 1)
        return round(min(p["start"] + k * p["step"], p["end"]), 2)
    return p["start"] - min(int(z / 10.001), temp_blocks(p) - 1) * TEMP_STEP


_Z = re.compile(rb"^;\s*(?:Z|Z_HEIGHT)\s*:\s*([-\d.]+)\s*$")
_LAYER = re.compile(rb"^;\s*(?:LAYER_CHANGE|CHANGE_LAYER)\s*$")
# a move of the extruder alone: "G1 E-1.234 F1800" (retraction) or "G1 E1.234 F1800" (back again)
_E_ONLY = re.compile(rb"^G1 E(-?[\d.]+)(?: F([\d.]+))?\s*(;.*)?$")
_F = re.compile(rb" F[\d.]+")
_HAS_E = re.compile(rb" E([\d.]+)")
_HAS_XY = re.compile(rb" [XY]-?[\d.]")


def _num_text(v: float, digits: int = 5) -> str:
    """G-code number as Orca writes it: no trailing zeros ("0.8", "1", "0")."""
    t = f"{v:.{digits}f}"
    if "." in t:
        t = t.rstrip("0").rstrip(".")
    return t if t not in ("", "-0") else "0"


def mvs_feedrate(p: dict, mvs: float) -> float:
    """mm/min for mvs mm³/s with the test's line (Orca's Flow::mm3_per_mm × flow ratio)."""
    lh, lw = float(p.get("lh") or 0.32), float(p.get("lw") or 0.7)
    mm3 = lh * (lw - lh * (1 - 0.25 * math.pi)) * float(p.get("flow") or 1.0)
    return mvs / mm3 * 60


def _retract_line(line: bytes, s: bytes, kind: str, v: float, p: dict) -> bytes | None:
    """The test's retraction (or the move back) with the length/speed v; None: not one of the test."""
    m = _E_ONLY.match(s)
    if not m:
        return None
    e = float(m[1])
    if abs(abs(e) - RETRACT_MARK) > 0.0005:
        return None
    if kind == "retract":
        length, feed = v, m[2].decode() if m[2] else None
    else:
        length, feed = float(p.get("length") or 0.8), _num_text(v * 60, 0)
    sign = "-" if e < 0 and length > 0 else ""
    new = f"G1 E{sign}{_num_text(length)}" + (f" F{feed}" if feed else "")
    nl = b"\r\n" if line.endswith(b"\r\n") else b"\n"
    return new.encode() + nl


def _speed_line(line: bytes, s: bytes, feed: bytes) -> bytes | None:
    """mvs: a speed of the vase wall ("G1 F…" or an extruding move with F) → the speed of the height."""
    if not s.startswith(b"G1 ") or b" F" not in s:
        return None
    pure_f = re.fullmatch(rb"G1 F[\d.]+\s*(;.*)?", s) is not None
    if not pure_f:
        e = _HAS_E.search(s)  # only forward extrusion along the wall, no travel and no retraction
        if not e or not _HAS_XY.search(s) or b" E-" in s:
            return None
    return _F.sub(b" F" + feed, line, count=1)


def comment(kind: str, v) -> str:
    if kind == "retract":
        return f"; Plateful calibration: retraction length {v} mm"
    if kind == "retract_speed":
        return f"; Plateful calibration: retraction speed {v} mm/s"
    return f"; Plateful calibration: max volumetric speed {v} mm3/s"


def insert(data: bytes, kind: str, p: dict, fl: str) -> tuple[bytes, int]:
    """Insert the test's command after the height comment of every layer change where the value changes.
    Pressure advance: Orca writes none of its own for the test (apply()), so ours is the last one that counts.
    Retraction and max volumetric speed: a comment at every new value, and the moves of the layer get it.
    → (new G-code, number of commands or new values)."""
    if kind not in TOWERS:
        return data, 0
    rewrite = kind in ("retract", "retract_speed", "mvs")
    first_layer = True
    out: list[bytes] = []
    last = None
    cur = None
    feed = b""
    pending = False
    count = 0
    for line in data.splitlines(keepends=True):
        s = line.strip()
        if rewrite and cur is not None:
            new = (_retract_line(line, s, kind, cur, p) if kind != "mvs"
                   else None if first_layer else _speed_line(line, s, feed))
            if new is not None:
                line = new
        out.append(line)
        if _LAYER.match(s):
            pending = True
            continue
        if pending:
            m = _Z.match(s)
            if not m:
                continue
            pending = False
            z = float(m[1])
            v = value_at(kind, p, z)
            if kind == "mvs":
                # the first layer keeps Orca's speed (bottom and brim must stick)
                first_layer = cur is None and z <= float(p.get("lh") or 0.32) * 1.5
                feed = _num_text(mvs_feedrate(p, v), 0).encode()
            cur = v
            if v != last:
                last = v
                cmd = (pa_command(fl, v) if kind == "pa" else temp_command(v) if kind == "temp"
                       else comment(kind, v))
                nl = b"\r\n" if line.endswith(b"\r\n") else b"\n"
                out.append(cmd.encode() + nl)
                count += 1
    return b"".join(out), count


_PLATE_GCODE = re.compile(r"^Metadata/plate_\d+\.gcode$")


def postprocess(workdir: Path, output: str, kind: str, p: dict, fl: str) -> int:
    """Change the print file of a slice (plain G-code or a Bambu .gcode.3mf with its MD5) and the plate's
    G-code next to it. → commands inserted."""
    if kind not in TOWERS:
        return 0
    path = workdir / output
    count = 0
    if output.endswith(".gcode.3mf"):
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            replace: dict[str, bytes] = {}
            for n in names:
                if _PLATE_GCODE.match(n):
                    new, count = insert(z.read(n), kind, p, fl)
                    replace[n] = new
                    if n + ".md5" in names:
                        replace[n + ".md5"] = hashlib.md5(new).hexdigest().upper().encode()
        tmp = path.with_name(path.name + ".tmp")
        gcode.rewrite_3mf(path, tmp, replace)
        tmp.replace(path)
    else:
        new, count = insert(path.read_bytes(), kind, p, fl)
        path.write_bytes(new)
    for g in workdir.glob("plate_*.gcode"):
        new, _ = insert(g.read_bytes(), kind, p, fl)
        g.write_bytes(new)
    return count


# --- Results ---------------------------------------------------------------------------------------

def result(kind: str, layout: dict, choice: int, base: dict) -> dict:
    """Chosen field/band (1-based) → {"value", "values": {Orca key: value}}. base: current profile values."""
    if kind == "flow":
        f = next((x for x in layout.get("fields") or [] if x["n"] == choice), None)
        if not f:
            raise CalibError("choice_invalid")
        cur = float(base.get("filament_flow_ratio") or 1.0)
        v = round(cur + f["offset"], 3)
        return {"value": v, "values": {"filament_flow_ratio": v}}
    if kind == "fit":
        h = next((x for x in layout.get("holes") or [] if x["n"] == choice), None)
        if not h:
            raise CalibError("choice_invalid")
        v = round(float(h["clearance"]), 2)
        return {"value": v, "values": {"xy_hole_compensation": v}}
    b = next((x for x in layout.get("bands") or [] if x["n"] == choice), None)
    if not b:
        raise CalibError("choice_invalid")
    if kind == "pa":
        v = round(float(b["value"]), 4)
        return {"value": v, "values": {"enable_pressure_advance": True, "pressure_advance": v}}
    if kind == "retract":
        v = round(float(b["value"]), 2)
        return {"value": v, "values": {"filament_retraction_length": v}}
    if kind == "retract_speed":
        v = int(round(float(b["value"])))
        return {"value": v, "values": {"filament_retraction_speed": v}}
    if kind == "mvs":
        # the band picked is the first one that got matte or holes: 15 % below it, in 0.5 mm³/s
        v = max(0.5, math.floor(float(b["value"]) * MVS_MARGIN * 2) / 2)
        return {"value": v, "values": {"filament_max_volumetric_speed": v}}
    t = int(b["value"])
    return {"value": t, "values": {"nozzle_temperature": t, "nozzle_temperature_initial_layer": t + 5}}

