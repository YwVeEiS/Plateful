"""Printer models Plateful knows: which engine profiles, build plates and quality levels belong to them.

Basic settings (quality, supports, adhesion, strength, build plate) are translated into Orca values
here. Advanced (M4) later sets single values directly.
"""

from __future__ import annotations

import re

from . import bedtemps, machines, scene
from .library import library
from .profiles import PROFILE_ERRORS, Library, ProfileError, first_value

# Build plates as Plateful calls them → Orca name (`curr_bed_type`)
PLATES = {
    "textured": "Textured PEI Plate",
    "smooth": "High Temp Plate",
    "shimmer": "Textured PEI Plate",  # effect plate, temperatures like textured
    "supertack": "Supertack Plate",
    "cool": "Cool Plate",
    "engineering": "Engineering Plate",
}

MODELS: dict[str, dict] = {
    "snapmaker_u1": {
        "label": "Snapmaker U1",
        "protocol": "moonraker",
        "vendor": "Snapmaker",
        "machine": "Snapmaker U1 (0.4 nozzle)",
        "quality": {
            "fast": "0.28mm Standard @Snapmaker U1 (0.4 nozzle)",
            "standard": "0.20mm Standard @Snapmaker U1 (0.4 nozzle)",
            "fine": "0.12mm Standard @Snapmaker U1 (0.4 nozzle)",
        },
        "plates": ["textured", "smooth", "shimmer"],
        "default_plate": "textured",
        "tools": 4,
        "toolchanger": True,  # one hotend per tool: after a hotend swap the tool offset is calibrated anew
        "output": "gcode",
        "filament_vendor": "Snapmaker",
    },
    "bambu_p1s": {
        "label": "Bambu Lab P1S",
        "protocol": "bambu",
        "vendor": "BBL",
        "machine": "Bambu Lab P1S 0.4 nozzle",
        "quality": {
            "fast": "0.24mm Draft @BBL X1C",
            "standard": "0.20mm Standard @BBL X1C",
            "fine": "0.12mm Fine @BBL X1C",
        },
        "plates": ["textured", "smooth", "shimmer", "supertack", "cool", "engineering"],
        "default_plate": "textured",
        "tools": 4,
        "output": "gcode.3mf",
        "filament_vendor": "Bambu Lab",
    },
    "bambu_x1c": {
        "label": "Bambu Lab X1 Carbon",
        "protocol": "bambu",
        "vendor": "BBL",
        "machine": "Bambu Lab X1 Carbon 0.4 nozzle",
        "quality": {
            "fast": "0.24mm Draft @BBL X1C",
            "standard": "0.20mm Standard @BBL X1C",
            "fine": "0.12mm Fine @BBL X1C",
        },
        "plates": ["textured", "smooth", "shimmer", "supertack", "cool", "engineering"],
        "default_plate": "textured",
        "tools": 4,
        "output": "gcode.3mf",
        "filament_vendor": "Bambu Lab",
    },
}

# Model code per Orca printer model (`model_id` in Orca's BBL machine models). Goes into the print file
# (slice_info.config): without it a Bambu printer warns that the file was sliced for another printer.
BAMBU_MODEL_IDS = {
    "Bambu Lab X1 Carbon": "BL-P001",
    "Bambu Lab X1": "BL-P002",
    "Bambu Lab X1E": "C13",
    "Bambu Lab P1P": "C11",
    "Bambu Lab P1S": "C12",
    "Bambu Lab A1 mini": "N1",
    "Bambu Lab A1": "N2S",
}

# Bambu meldet Modellcodes per SSDP/MQTT
BAMBU_MODEL_CODES = {
    "C11": "bambu_p1s",  # P1P (often a P1P with the P1S upgrade)
    "C12": "bambu_p1s",  # P1S
    "BL-P001": "bambu_x1c",
    "BL-P002": "bambu_x1c",  # X1
    "C13": "bambu_x1c",  # X1E
    "N1": "orca:Bambu Lab A1 mini 0.4 nozzle",
    "N2S": "orca:Bambu Lab A1 0.4 nozzle",
}

# Average power draw while printing PLA in watts (estimates, for the electricity cost in the statistics).
# Per printer the value can be changed in its settings (`settings.power_w`).
POWER_W = {"snapmaker_u1": 130, "bambu_p1s": 110, "bambu_x1c": 120}
# Other models by words in their name: first match wins
POWER_W_BY_NAME = (("p1s", 110), ("p1p", 110), ("x1", 120), ("u1", 130), ("mk4", 90), ("core one", 90))
POWER_W_DEFAULT = 120


def power_watts(model_id: str | None) -> int:
    """Default power while printing for a model (see POWER_W)."""
    if model_id in POWER_W:
        return POWER_W[model_id]
    try:
        m = model(model_id)
        name = f"{m.get('label') or ''} {m.get('machine') or ''}".lower()
    except (KeyError, ProfileError, TypeError):
        name = str(model_id or "").lower()
    for word, w in POWER_W_BY_NAME:
        if word in name:
            return w
    return POWER_W_DEFAULT


def auto_flow_dynamics(model_id: str | None) -> bool:
    """Does the printer measure flow dynamics (pressure advance) itself with its lidar at the print start
    (option `flow_cali`)? Only the X1 family; P1/A1 have no lidar."""
    if model_id == "bambu_x1c":
        return True
    try:
        m = model(model_id)
    except (KeyError, ProfileError, TypeError):
        return False
    return m.get("protocol") == "bambu" and "X1" in (m.get("machine") or "")


def machine_flat(m: dict) -> dict:
    """The model's resolved printer profile (generic models carry it, built-in ones are read from the library)."""
    if m.get("machine_flat"):
        return m["machine_flat"]
    return library().flat("machine", m["machine"], m["vendor"])


def gcode_flavor(m: dict, machine: dict | None = None) -> str:
    """How the printer reads G-code (pressure advance and friends): klipper, bambu (M900 … L1000 M10),
    marlin (M900), prusa (M572), reprap."""
    if m.get("protocol") == "bambu":
        return "bambu"
    if m.get("protocol") == "prusalink":
        return "prusa"
    fl = str(first_value((machine or m.get("machine_flat") or {}).get("gcode_flavor")) or "").lower()
    if fl == "klipper" or m.get("protocol") == "moonraker":
        return "klipper"
    if fl == "reprapfirmware":
        return "reprap"
    return "marlin"


def capabilities(model_id: str | None) -> dict:
    """What a printer model can do, from its profile alone (the connection adds its own in printers/):

    bed_size            [width, depth] in mm, or None when the profile can't be read
    gcode_flavor        see gcode_flavor(), None for unknown models
    auto_flow_dynamics  measures flow dynamics itself at the start (X1 lidar), see auto_flow_dynamics()
    tool_offset         toolchanger: after a hotend swap the tool offset is calibrated anew (maintenance)
    bed_mesh            the start G-code probes the bed with BED_MESH_CALIBRATE (Klipper): Plateful can limit it
                        to the first layer (engine/bedmesh.py, printer setting adaptive_mesh)
    """
    out = {"bed_size": None, "gcode_flavor": None, "auto_flow_dynamics": False, "tool_offset": False, "bed_mesh": False}
    try:
        m = model(model_id)
    except PROFILE_ERRORS:  # unknown model, imported profile gone, …
        return out
    try:
        flat = machine_flat(m)
    except PROFILE_ERRORS:  # missing or broken profiles: no bed size, flavor by protocol
        flat = None
    out["bed_size"] = list(scene.bed_size(flat)) if flat else None
    out["gcode_flavor"] = gcode_flavor(m, flat)
    out["auto_flow_dynamics"] = auto_flow_dynamics(model_id)
    out["tool_offset"] = bool(m.get("toolchanger"))
    out["bed_mesh"] = flat is not None and "BED_MESH_CALIBRATE" in str(
        first_value(flat.get("machine_start_gcode")) or ""
    )
    return out


QUALITIES = ("fast", "standard", "fine")
SUPPORTS = ("off", "auto", "everywhere")
ADHESION = ("auto", "on", "off")
STRENGTH = ("light", "normal", "strong")

BASIC_DEFAULTS = {"quality": "standard", "supports": "off", "adhesion": "auto", "strength": "normal"}
# optional extra of the purpose "decor" (B8): seam at the back, ironing of the topmost surface. Only sent
# while the chip matches; missing = nothing extra.
FINISH = ("decor",)


def model(model_id: str) -> dict:
    """Built-in model, any system printer of the engine (`orca:…`) or an imported printer profile (`user:…`).
    Raises KeyError for unknown ids."""
    if model_id in MODELS:
        return MODELS[model_id]
    if isinstance(model_id, str) and model_id.startswith(machines.USER):
        return machines.user_model(model_id)
    if isinstance(model_id, str) and model_id.startswith(machines.ORCA):
        return machines.orca_model(library(), model_id)
    raise KeyError(model_id)


def known(model_id: str) -> bool:
    try:
        model(model_id)
        return True
    except (KeyError, ProfileError):
        return False


def compatible_profiles(lib: Library, kind: str, m: dict) -> list[str]:
    """Process/filament profiles for a model (built-in: explicit compatible_printers; others like Orca)."""
    if m.get("generic"):
        return machines.compatible(lib, kind, m["machine"], m["machine_flat"])
    return lib.compatible(kind, m["machine"])


def system_processes(lib: Library, m: dict) -> list[dict]:
    """Orca process profiles for this model: [{name, layer_height}], sorted by layer height."""
    out = []
    for name in compatible_profiles(lib, "process", m):
        try:
            lh = first_value(lib.flat("process", name, m["vendor"]).get("layer_height"))
        except ProfileError:
            continue
        out.append({"name": name, "layer_height": lh})

    def key(x):
        try:
            return (float(x["layer_height"]), x["name"].lower())
        except (TypeError, ValueError):
            return (99.0, x["name"].lower())

    return sorted(out, key=key)


def system_filaments(lib: Library, m: dict) -> list[dict]:
    """Orca filament profiles for this model: [{name, type, vendor}] (generic models also get the universal ones)."""
    out = _filaments_for(lib, m["machine"], m.get("machine_flat") if m.get("generic") else None)
    if m.get("generic"):
        seen = {f["name"] for f in out}
        out = out + [f for f in _filaments_named(lib, machines.universal(lib, "filament")) if f["name"] not in seen]
    return [{"name": f["name"], "type": f["type"], "vendor": f["vendor"]} for f in out]


def fits(flat: dict, m: dict) -> bool:
    """Is a flat process/filament profile meant for this model?"""
    cp = flat.get("compatible_printers") or []
    if any(p in cp for p in library().printers_for(m["machine"])):
        return True
    if m.get("generic") and not cp:
        cond = flat.get("compatible_printers_condition") or ""
        return machines.condition_matches(str(cond), m["machine_flat"]) if cond else True
    return False


def _norm(s: str) -> str:
    return "".join(ch for ch in (s or "").lower() if ch.isalnum())


def same_printer(model_id: str, creator: str | None) -> bool:
    """Were a 3MF's settings made for this printer model? creator = printer_model or
    printer_settings_id from the file ("Bambu Lab P2S", "Snapmaker U1 (0.4 nozzle)"). Unknown counts as the same."""
    if not creator or not known(model_id):
        return True
    m = model(model_id)
    c = _norm(creator)
    return any(_norm(n) and (c.startswith(_norm(n)) or _norm(n).startswith(c)) for n in (m["label"], m["machine"]))


# Settings that belong to the shape (layers, walls, infill, supports, brim, seam …). If the settings
# of a 3MF come from another printer, Plateful only takes these; speeds, accelerations,
# temperatures, fans and retraction come from the own printer's profile.
DESIGN_KEYS = (
    "layer_height",
    "initial_layer_print_height",
    "wall_loops",
    "top_shell_layers",
    "bottom_shell_layers",
    "top_shell_thickness",
    "bottom_shell_thickness",
    "sparse_infill_density",
    "sparse_infill_pattern",
    "top_surface_pattern",
    "bottom_surface_pattern",
    "internal_solid_infill_pattern",
    "infill_direction",
    "enable_support",
    "support_type",
    "support_style",
    "support_on_build_plate_only",
    "support_threshold_angle",
    "support_critical_regions_only",
    "support_top_z_distance",
    "support_bottom_z_distance",
    "support_interface_top_layers",
    "support_interface_bottom_layers",
    "support_object_xy_distance",
    "support_interface_pattern",
    "support_base_pattern",
    "support_base_pattern_spacing",
    "enforce_support_layers",
    "tree_support_branch_angle",
    "tree_support_branch_diameter",
    "tree_support_wall_count",
    "brim_type",
    "brim_width",
    "brim_object_gap",
    "raft_layers",
    "skirt_loops",
    "skirt_distance",
    "seam_position",
    "ironing_type",
    "wall_generator",
    "wall_sequence",
    "only_one_wall_top",
    "fuzzy_skin",
    "fuzzy_skin_thickness",
    "fuzzy_skin_point_distance",
    "elefant_foot_compensation",
    "xy_hole_compensation",
    "xy_contour_compensation",
    "spiral_mode",
    "detect_thin_wall",
    "enable_prime_tower",
    "prime_tower_width",
)


def basic_overrides(basic: dict, plate: str) -> dict:
    """Basic settings → Orca process values (without the quality, the process profile picks that)."""
    o: dict = {"curr_bed_type": PLATES.get(plate, PLATES["textured"])}
    s = basic.get("supports", "off")
    if s == "off":
        o["enable_support"] = "0"
    else:
        o["enable_support"] = "1"
        o["support_type"] = "tree(auto)"
        o["support_on_build_plate_only"] = "1" if s == "auto" else "0"
    a = basic.get("adhesion", "auto")
    if a == "on":
        o["brim_type"] = "outer_only"
        o["brim_width"] = "5"
    elif a == "off":
        o["brim_type"] = "no_brim"
    else:
        o["brim_type"] = "auto_brim"
    st = basic.get("strength", "normal")
    if st == "light":
        o["wall_loops"] = "2"
        o["sparse_infill_density"] = "10%"
    elif st == "strong":
        o["wall_loops"] = "4"
        o["sparse_infill_density"] = "30%"
        o["top_shell_layers"] = "5"
        o["bottom_shell_layers"] = "4"
    if basic.get("finish") == "decor":
        o["seam_position"] = "back"
        o["ironing_type"] = "topmost"
    return o


# --- Advanced: the most common Orca values -----------------------------------------------
# key = Orca key; scope process (process profile) or filament (every filament profile).
# bed_temperature is a name of its own: it sets the bed temperature of the chosen build plate.
_INFILL = [
    "grid",
    "gyroid",
    "cubic",
    "crosshatch",
    "honeycomb",
    "3dhoneycomb",
    "lightning",
    "triangles",
    "adaptivecubic",
    "line",
    "rectilinear",
    "concentric",
]
_TOP = [
    "monotonicline",
    "monotonic",
    "rectilinear",
    "concentric",
    "alignedrectilinear",
    "hilbertcurve",
    "archimedeanchords",
    "octagramspiral",
]
ADVANCED: list[dict] = [
    # Quality
    {"key": "layer_height", "group": "quality", "type": "float", "min": 0.04, "max": 0.4, "step": 0.02, "unit": "mm"},
    {
        "key": "initial_layer_print_height",
        "group": "quality",
        "type": "float",
        "min": 0.1,
        "max": 0.4,
        "step": 0.02,
        "unit": "mm",
    },
    {"key": "seam_position", "group": "quality", "type": "enum", "options": ["aligned", "nearest", "back", "random"]},
    {"key": "ironing_type", "group": "quality", "type": "enum", "options": ["no ironing", "top", "topmost", "solid"]},
    {"key": "wall_generator", "group": "quality", "type": "enum", "options": ["classic", "arachne"]},
    {
        "key": "fuzzy_skin",
        "group": "quality",
        "type": "enum",
        "options": ["none", "external", "all", "allwalls"],
        "default": "none",
    },
    {
        "key": "elefant_foot_compensation",
        "group": "quality",
        "type": "float",
        "min": 0,
        "max": 1,
        "step": 0.05,
        "unit": "mm",
    },
    # holes bigger (+) or smaller (−) per side; the fit calibration (K2) gives a model its value on request
    {
        "key": "xy_hole_compensation",
        "group": "quality",
        "type": "float",
        "min": -0.5,
        "max": 1,
        "step": 0.05,
        "unit": "mm",
    },
    # Festigkeit
    {"key": "wall_loops", "group": "strength", "type": "int", "min": 1, "max": 20},
    {"key": "top_shell_layers", "group": "strength", "type": "int", "min": 0, "max": 30},
    {"key": "bottom_shell_layers", "group": "strength", "type": "int", "min": 0, "max": 30},
    {
        "key": "sparse_infill_density",
        "group": "strength",
        "type": "percent",
        "min": 0,
        "max": 100,
        "step": 5,
        "unit": "%",
    },
    {"key": "sparse_infill_pattern", "group": "strength", "type": "enum", "options": _INFILL},
    {"key": "top_surface_pattern", "group": "strength", "type": "enum", "options": _TOP},
    {"key": "only_one_wall_top", "group": "strength", "type": "bool"},
    {"key": "detect_thin_wall", "group": "strength", "type": "bool"},
    # Geschwindigkeit
    {"key": "outer_wall_speed", "group": "speed", "type": "int", "min": 10, "max": 1000, "step": 10, "unit": "mm/s"},
    {"key": "inner_wall_speed", "group": "speed", "type": "int", "min": 10, "max": 1000, "step": 10, "unit": "mm/s"},
    {"key": "sparse_infill_speed", "group": "speed", "type": "int", "min": 10, "max": 1000, "step": 10, "unit": "mm/s"},
    {"key": "top_surface_speed", "group": "speed", "type": "int", "min": 10, "max": 1000, "step": 10, "unit": "mm/s"},
    {"key": "initial_layer_speed", "group": "speed", "type": "int", "min": 5, "max": 500, "step": 5, "unit": "mm/s"},
    # Supports and adhesion
    {
        "key": "support_type",
        "group": "support",
        "type": "enum",
        "options": ["tree(auto)", "normal(auto)", "tree(manual)", "normal(manual)"],
    },
    {"key": "support_threshold_angle", "group": "support", "type": "int", "min": 0, "max": 90, "step": 5, "unit": "°"},
    {
        "key": "support_top_z_distance",
        "group": "support",
        "type": "float",
        "min": 0,
        "max": 1,
        "step": 0.02,
        "unit": "mm",
    },
    {"key": "brim_width", "group": "support", "type": "float", "min": 0, "max": 20, "step": 1, "unit": "mm"},
    {"key": "skirt_loops", "group": "support", "type": "int", "min": 0, "max": 10},
    # Filament
    {
        "key": "nozzle_temperature",
        "group": "filament",
        "type": "int",
        "min": 150,
        "max": 320,
        "step": 5,
        "unit": "°C",
        "scope": "filament",
    },
    {
        "key": "nozzle_temperature_initial_layer",
        "group": "filament",
        "type": "int",
        "min": 150,
        "max": 320,
        "step": 5,
        "unit": "°C",
        "scope": "filament",
    },
    {
        "key": "bed_temperature",
        "group": "filament",
        "type": "int",
        "min": 0,
        "max": 120,
        "step": 5,
        "unit": "°C",
        "scope": "filament",
    },
    {
        "key": "fan_max_speed",
        "group": "filament",
        "type": "int",
        "min": 0,
        "max": 100,
        "step": 5,
        "unit": "%",
        "scope": "filament",
    },
    {
        "key": "filament_flow_ratio",
        "group": "filament",
        "type": "float",
        "min": 0.5,
        "max": 1.5,
        "step": 0.01,
        "scope": "filament",
    },
    {
        "key": "filament_retraction_length",
        "group": "filament",
        "type": "float",
        "min": 0,
        "max": 10,
        "step": 0.1,
        "unit": "mm",
        "scope": "filament",
    },
    # Sonstiges
    {"key": "enable_prime_tower", "group": "other", "type": "bool"},
    {"key": "enable_arc_fitting", "group": "other", "type": "bool"},
    {"key": "print_sequence", "group": "other", "type": "enum", "options": ["by layer", "by object"]},
]
ADVANCED_BY_KEY = {f["key"]: f for f in ADVANCED}

# Bed temperature of the build plate → Orca key in the filament profile
PLATE_TEMP_KEYS = bedtemps.PLATE_TEMP_KEYS


def clean_value(f: dict, v):
    """Check a value for a field (ADVANCED or profile editor); None if invalid."""
    if v is None or v == "":
        return None
    t = f["type"]
    try:
        if t == "enum":
            return v if v in f["options"] else None
        if t == "bool":
            return bool(v) if isinstance(v, bool) else str(v).lower() in ("1", "true", "on")
        n = float(str(v).rstrip("%"))
        if n != n or not f["min"] <= n <= f["max"]:
            return None
        return int(round(n)) if t in ("int", "percent") else round(n, 3)
    except (TypeError, ValueError):
        return None


def clean_advanced(values: dict | None) -> dict:
    """Only known keys with valid values; everything else is dropped."""
    out: dict = {}
    for k, v in (values or {}).items():
        f = ADVANCED_BY_KEY.get(k)
        if f:
            c = clean_value(f, v)
            if c is not None:
                out[k] = c
    return out


def orca_value(f: dict, v) -> str:
    if f["type"] == "bool":
        return "1" if v else "0"
    if f["type"] == "percent" or f.get("pct"):  # pct: a float Orca keeps as a percentage ("99.5%")
        return f"{v}%"
    return str(v)


def _set(d: dict, key: str, value: str) -> None:
    """Set a value; list values (per filament or printer variant) get it in every entry."""
    old = d.get(key)
    d[key] = [value] * len(old) if isinstance(old, list) and old else value


def apply_advanced(
    advanced: dict, plate_type: str, process: dict | None = None, filaments: list[dict] | None = None
) -> None:
    """Write advanced values into process or filament profiles (or a 3MF's project values)."""
    bed_keys = PLATE_TEMP_KEYS.get(PLATES.get(plate_type, PLATES["textured"]), ())
    for k, v in advanced.items():
        f = ADVANCED_BY_KEY[k]
        val = orca_value(f, v)
        if f.get("scope") == "filament":
            keys = bed_keys if k == "bed_temperature" else (k,)
            for fd in filaments or []:
                for key in keys:
                    _set(fd, key, val)
        elif process is not None:
            _set(process, k, val)


def field_value(f: dict, raw):
    """Profile value (Orca text, often a list) → value for the web app; None if missing or not fitting."""
    raw = first_value(raw)
    if raw is None:
        raw = f.get("default")
    if raw is None:
        return None
    if f["type"] == "bool":
        return str(raw).lower() in ("1", "true")
    if f["type"] == "enum":
        return str(raw)
    try:
        n = float(str(raw).rstrip("%"))
    except ValueError:
        return None
    return int(round(n)) if f["type"] in ("int", "percent") else round(n, 3)


def advanced_defaults(process: dict, filament: dict, plate_type: str) -> dict:
    """Values from the profiles so the web app shows what applies without changes."""
    out: dict = {}
    plate = PLATES.get(plate_type, PLATES["textured"])
    bed_keys = PLATE_TEMP_KEYS.get(plate, ())
    filament = dict(filament)
    bedtemps.fill_profile(filament, plate)  # what slicing heats the bed to (engine/bedtemps.py)
    for f in ADVANCED:
        k = f["key"]
        src = filament if f.get("scope") == "filament" else process
        v = field_value(f, src.get(bed_keys[0] if k == "bed_temperature" and bed_keys else k))
        if v is not None:
            out[k] = v
    return out


def clean_basic(values: dict | None) -> dict:
    v = dict(BASIC_DEFAULTS)
    for k, allowed in (("quality", QUALITIES), ("supports", SUPPORTS), ("adhesion", ADHESION), ("strength", STRENGTH)):
        if values and values.get(k) in allowed:
            v[k] = values[k]
    if values and values.get("finish") in FINISH:
        v["finish"] = values["finish"]
    return v


# --- Choose filament profiles ---------------------------------------------------------

_filament_cache: dict[tuple[int, str], list[dict]] = {}


def _filaments_named(lib: Library, names: list[str]) -> list[dict]:
    key = (id(lib), "\0universal")
    if key not in _filament_cache:
        out = []
        for name in names:
            try:
                d = lib.flat("filament", name)
            except PROFILE_ERRORS:
                continue
            out.append(
                {
                    "name": name,
                    "type": _norm_type(first_value(d.get("filament_type"))),
                    "vendor": str(first_value(d.get("filament_vendor")) or ""),
                    "id": str(d.get("filament_id") or ""),
                }
            )
        _filament_cache[key] = out
    return _filament_cache[key]


def _filaments_for(lib: Library, machine: str, machine_flat: dict | None = None) -> list[dict]:
    key = (id(lib), machine)
    if key not in _filament_cache:
        out = []
        names = (
            machines.compatible(lib, "filament", machine, machine_flat)
            if machine_flat is not None
            else lib.compatible("filament", machine)
        )
        for name in names:
            try:
                d = lib.flat("filament", name)
            except PROFILE_ERRORS:  # skip broken profiles
                continue
            out.append(
                {
                    "name": name,
                    "type": _norm_type(first_value(d.get("filament_type"))),
                    "vendor": str(first_value(d.get("filament_vendor")) or ""),
                    "id": str(d.get("filament_id") or ""),
                }
            )
        _filament_cache[key] = out
    return _filament_cache[key]


TYPE_ALIASES = {"PET": "PETG"}


def _norm_type(t) -> str:
    t = str(t or "").upper().strip()
    return TYPE_ALIASES.get(t, t)


def _words(s: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9+]+", s.lower()) if w}


# Materials that print like another one: the base of a type ("PET" of "PET-CF") → bases to try after it.
_KIN = {
    "PET": ("PETG",),
    "PCTG": ("PETG",),
    "PA6": ("PA",),
    "PA12": ("PA",),
    "PPA": ("PA",),
    "ABS": ("ASA",),
    "ASA": ("ABS",),
    "HIPS": ("ABS",),
}
_FIBRES = ("CF", "GF")


def family(material: str) -> list[str]:
    """Types to try, in order, when the printer has no profile for this material: with fibre first the filled
    variants of the material and its kin, then the unfilled ones (PET-CF → PET-GF, PETG-CF, PETG-GF, PETG).
    Never PLA unless it is a PLA. Empty for materials without kin (PP, PE, PPS …)."""
    head = re.split(r"[\s+]", material.upper().strip())[0]  # "PLA+", "PETG HF" → PLA, PETG
    base, _, rest = head.partition("-")
    bases = (base, *_KIN.get(base, ()))
    out: list[str] = []
    if rest[:2] in _FIBRES:
        out += [t for b in bases for t in (f"{b}-{rest}", *(f"{b}-{f}" for f in _FIBRES))]
    out += [TYPE_ALIASES.get(b, b) for b in bases]
    seen = {material.upper().strip()}
    return [t for t in out if not (t in seen or seen.add(t))]


def loaded_material(material: str | None, sub_type: str | None = None) -> str:
    """The material of a slot as one type: a fibre given as subtype joins it ("PET" + "CF" → "PET-CF")."""
    t = str(material or "PLA").upper().strip()
    sub = str(sub_type or "").upper().strip()
    if sub in _FIBRES and "-" not in t:
        t = f"{t}-{sub}"
    return _norm_type(t)


def pick_filament(
    lib: Library,
    model_id: str,
    material: str | None,
    sub_type: str | None = None,
    vendor: str | None = None,
    bambu_id: str | None = None,
) -> str:
    """Matching filament profile for a loaded material (type like "PLA", subtype like "Silk")."""
    return pick_filament_info(lib, model_id, material, sub_type, vendor, bambu_id)[0]


def pick_filament_info(
    lib: Library,
    model_id: str,
    material: str | None,
    sub_type: str | None = None,
    vendor: str | None = None,
    bambu_id: str | None = None,
) -> tuple[str, str | None]:
    """pick_filament and how it got there: (profile, None) for the material's own profile, (profile, "family") for
    one of a related material (family), (profile, "none") when the printer has nothing close and PLA was taken."""
    m = model(model_id)
    candidates = _filaments_for(lib, m["machine"], m.get("machine_flat") if m.get("generic") else None)
    material = loaded_material(material, sub_type)
    if str(sub_type or "").upper().strip() in _FIBRES:
        sub_type = None  # part of the material now
    if bambu_id:
        for c in candidates:
            if c["id"] == bambu_id:
                return c["name"], None
    if m.get("generic") and not any(c["type"] == material for c in candidates):
        # the printer's own list lacks this material: fall back to the unrestricted profiles
        candidates = candidates + _filaments_named(lib, machines.universal(lib, "filament"))
    fallback = None
    same_type = [c for c in candidates if c["type"] == material]
    for kin in family(material) if not same_type else ():
        same_type = [c for c in candidates if c["type"] == kin]
        if same_type:
            fallback, material = "family", kin
            break
    if not same_type:
        same_type = [c for c in candidates if c["type"] == "PLA"]
        fallback, material = ("none" if material != "PLA" else None), "PLA"
    if not same_type:
        raise KeyError(f"No filament profile for {material} on {m['label']}")
    sub = _words(sub_type or "") - {"basic", "none"}
    vend = (vendor or "").lower()

    def score(c: dict) -> tuple:
        words = _words(c["name"])
        s = 0
        if sub and sub <= words:
            s += 4
        elif not sub and not (
            words
            - {
                "generic",
                "bambu",
                "snapmaker",
                "lab",
                "basic",
                material.lower(),
                "bbl",
                "x1c",
                "p1s",
                "u1",
                "0",
                "4",
                "nozzle",
            }
        ):
            s += 2  # plain profile when no subtype is asked for
        if vend and (vend in c["vendor"].lower() or vend.split()[0] in words):
            s += 3
        if "generic" in words:
            s += 1
        if (
            words
            & {
                "support",
                "esd",
                "translucent",
                "glow",
                "metal",
                "marble",
                "sparkle",
                "galaxy",
                "wood",
                "aero",
                "gradient",
                "starlight",
            }
            - sub
        ):
            s -= 5  # special filaments only when asked for
        if "basic" in words and not sub:
            s += 1
        return (s, -len(c["name"]))

    return max(same_type, key=score)["name"], fallback


def filament_profiles(model_id: str, tools: list[dict], mapping: list[int], wanted: list[dict]) -> list[str]:
    """Filament profile per model filament from what is loaded in the mapped tool/slot."""
    return filament_choice(model_id, tools, mapping, wanted)[0]


def filament_choice(
    model_id: str, tools: list[dict], mapping: list[int], wanted: list[dict]
) -> tuple[list[str], list[dict]]:
    """filament_profiles plus the filaments whose material has no profile of its own on this printer:
    [{"filament": i, "material", "profile", "kind": "family" | "none"}] (slice warning "profile_fallback")."""
    lib = library()
    fallbacks: list[dict] = []
    by_index = {t["index"]: t for t in tools}
    out = []
    allowed = None
    for i, want in enumerate(wanted or [{}]):
        t = by_index.get(mapping[i]) if i < len(mapping) else None
        named = ((t or {}).get("profile") or {}).get("name") if not ((t or {}).get("profile") or {}).get("id") else None
        if named:  # Orca profile set by hand for this slot (printers/slots.py)
            if allowed is None:
                allowed = {x["name"] for x in system_filaments(lib, model(model_id))}
            if named in allowed:
                out.append(named)
                continue
        material = (t or {}).get("type") or want.get("type") or "PLA"
        try:
            name, kind = pick_filament_info(
                lib,
                model_id,
                material,
                (t or {}).get("sub_type"),
                (t or {}).get("vendor"),
                (t or {}).get("bambu_id"),
            )
        except KeyError:
            name, kind = pick_filament(lib, model_id, "PLA"), "none"
        out.append(name)
        if kind:
            material = loaded_material(material, (t or {}).get("sub_type"))
            fallbacks.append({"filament": i, "material": material, "profile": name, "kind": kind})
    return out, fallbacks
