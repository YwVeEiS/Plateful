"""Guided calibration (feature 3): test models, slicer overrides, G-code changes and the formulas.

Three tests, each one plate with Orca's own calibration models (read from the Orca installation next to its
profiles, like the test models in samples.py; a test is hidden when its model is missing):

- flow: `filament_flow/Orca-LinearFlow.3mf` (11 patches, −5 … +5 %) or `_fine` (16 patches, −4 … +3.5 %).
  Each patch prints with `print_flow_ratio = (cur + x) / cur` (Orca's linear mode), the best one gives
  `filament_flow_ratio = cur + x`.
- pa: `pressure_advance/tower_with_seam.stl` (a 70 × 70 × 60 mm box), scaled to one mm per step. After slicing
  a pressure advance command goes in at every layer change: `start + int(z) * step`.
- temp: `temperature_tower/temperature_tower.stl` (37 blocks of 10 mm, 350 °C at the bottom, −5 °C each).
  The blocks of the material's range are cut out, the temperature changes per block: `start − int(z / 10.001) * 5`.

The process overrides are the ones of Orca's GUI calibration (Plater.cpp, OrcaSlicer 2.3.1), the G-code
commands the ones of its GCodeWriter. Orca's CLI has no calibration mode, so Plateful does it here.
"""
from __future__ import annotations

import hashlib
import math
import re
import zipfile
from pathlib import Path

from .. import config
from . import gcode, scene, sinking

KINDS = ("flow", "pa", "temp")
# recommended order: temperature first, then flow, then pressure advance
ORDER = ("temp", "flow", "pa")

FLOW_MODELS = {False: "filament_flow/Orca-LinearFlow.3mf", True: "filament_flow/Orca-LinearFlow_fine.3mf"}
PA_MODEL = "pressure_advance/tower_with_seam.stl"
TEMP_MODEL = "temperature_tower/temperature_tower.stl"

# nozzle temperature span per material (hot → cold), 5 °C per block
TEMP_RANGES = {"PLA": (230, 190), "PETG": (260, 230), "ABS": (270, 240), "ASA": (270, 240), "TPU": (240, 210)}
TEMP_STEP = 5
TEMP_BLOCK = 10.0
TEMP_TOP = 350          # temperature of the tower's lowest block
TEMP_BLOCKS = 37

# pressure advance: direct drive / bowden (Orca's defaults for the tower)
PA_DEFAULTS = {False: (0.0, 0.1, 0.002), True: (0.0, 1.0, 0.02)}
PA_MAX_HEIGHT = 60      # the tower's height in mm (one mm per step)

# rough time and filament per test on a 0.4 mm nozzle (shown before slicing; the slice says exactly)
ESTIMATE = {"flow": (30, 15), "pa": (20, 12), "temp": (55, 17)}  # measured on U1/P1S (default range)

FLAVORS = ("klipper", "bambu", "marlin", "prusa", "reprap")


class CalibError(Exception):
    pass


def calib_dir() -> Path:
    return Path(config.ORCA_PROFILES).parent / "calib"


def model_path(kind: str, fine: bool = False) -> Path:
    rel = FLOW_MODELS[bool(fine)] if kind == "flow" else PA_MODEL if kind == "pa" else TEMP_MODEL
    return calib_dir() / rel


def available(kind: str) -> bool:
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


def default_params(kind: str, material: str, bowden: bool = False) -> dict:
    if kind == "flow":
        return {"fine": False}
    if kind == "pa":
        start, end, step = PA_DEFAULTS[bool(bowden)]
        return {"start": start, "end": end, "step": step}
    start, end = temp_range(material)
    return {"start": start, "end": end}


def clean_params(kind: str, raw: dict | None, material: str, bowden: bool = False) -> dict:
    """Check the adjustable range ("More" → "Adjust"); anything missing comes from the defaults."""
    p = default_params(kind, material, bowden)
    raw = raw or {}
    try:
        if kind == "flow":
            p["fine"] = bool(raw.get("fine", p["fine"]))
        elif kind == "pa":
            for k in ("start", "end", "step"):
                if raw.get(k) is not None:
                    p[k] = round(float(raw[k]), 4)
            if not (0 <= p["start"] < p["end"] <= 2 and 0.0005 <= p["step"] <= 0.1):
                raise CalibError("calib_range")
            if pa_height(p) > PA_MAX_HEIGHT:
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


def build(kind: str, dst: Path, machine: dict, p: dict) -> dict:
    center = bed_center(machine)
    if kind == "flow":
        return build_flow(dst, center, p.get("fine", False), _num(machine.get("nozzle_diameter"), 0.4))
    if kind == "pa":
        return build_pa(dst, center, p)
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
    return p["start"] - min(int(z / 10.001), temp_blocks(p) - 1) * TEMP_STEP


_Z = re.compile(rb"^;\s*(?:Z|Z_HEIGHT)\s*:\s*([-\d.]+)\s*$")
_LAYER = re.compile(rb"^;\s*(?:LAYER_CHANGE|CHANGE_LAYER)\s*$")


def insert(data: bytes, kind: str, p: dict, fl: str) -> tuple[bytes, int]:
    """Insert the test's command after the height comment of every layer change where the value changes.
    Pressure advance: Orca writes none of its own for the test (apply()), so ours is the last one that counts.
    → (new G-code, number of commands)."""
    if kind not in ("pa", "temp"):
        return data, 0
    out: list[bytes] = []
    last = None
    pending = False
    count = 0
    for line in data.splitlines(keepends=True):
        out.append(line)
        s = line.strip()
        if _LAYER.match(s):
            pending = True
            continue
        if pending:
            m = _Z.match(s)
            if not m:
                continue
            pending = False
            v = value_at(kind, p, float(m[1]))
            if v != last:
                last = v
                cmd = pa_command(fl, v) if kind == "pa" else temp_command(v)
                nl = b"\r\n" if line.endswith(b"\r\n") else b"\n"
                out.append(cmd.encode() + nl)
                count += 1
    return b"".join(out), count


_PLATE_GCODE = re.compile(r"^Metadata/plate_\d+\.gcode$")


def postprocess(workdir: Path, output: str, kind: str, p: dict, fl: str) -> int:
    """Change the print file of a slice (plain G-code or a Bambu .gcode.3mf with its MD5) and the plate's
    G-code next to it. → commands inserted."""
    if kind not in ("pa", "temp"):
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
    b = next((x for x in layout.get("bands") or [] if x["n"] == choice), None)
    if not b:
        raise CalibError("choice_invalid")
    if kind == "pa":
        v = round(float(b["value"]), 4)
        return {"value": v, "values": {"enable_pressure_advance": True, "pressure_advance": v}}
    t = int(b["value"])
    return {"value": t, "values": {"nozzle_temperature": t, "nozzle_temperature_initial_layer": t + 5}}
