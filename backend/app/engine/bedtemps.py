"""Bed temperature for the chosen build plate: never Orca's built-in default.

Orca takes the bed temperature from the filament profile's key for the plate (`supertack_plate_temp` …). A key the
profile lacks falls back to Orca's own default (40 °C), which is far too cold for PETG on a SuperTack plate. A value
of 0 is Bambu's marker for "this plate does not suit this filament": Bambu Studio refuses to slice, Orca's CLI
(Snapmaker Orca 2.4.2) heats the bed to 0 °C without a word.

So before slicing every filament gets a real value for the plate:
- the profile's own value, or the one of the same plate for the other layer (first layer / other layers);
- textured and smooth PEI without a value (missing or 0): the profile's value of the other one (same temperatures);
- a missing key: the value of Bambu's base profile for the material (BED_TEMPS), else (material unknown) the
  filament's normal bed temperature;
- a 0 (plate unsuitable): the filament's normal bed temperature (textured plate), but never hotter than Bambu heats
  that plate for any filament (a SuperTack or Cool Plate is not made for 100 °C), and the slice gets a warning.
"""

from __future__ import annotations

from .materials import base_material, temps

# Orca's plate name (`curr_bed_type`) → key in the filament profile (other layers, first layer)
PLATE_TEMP_KEYS = {
    "Textured PEI Plate": ("textured_plate_temp", "textured_plate_temp_initial_layer"),
    "High Temp Plate": ("hot_plate_temp", "hot_plate_temp_initial_layer"),
    "Cool Plate": ("cool_plate_temp", "cool_plate_temp_initial_layer"),
    "Engineering Plate": ("eng_plate_temp", "eng_plate_temp_initial_layer"),
    "Supertack Plate": ("supertack_plate_temp", "supertack_plate_temp_initial_layer"),
}

_PLATES = ("cool", "supertack", "eng", "hot", "textured")
# Per material the bed temperature of Bambu's profiles (Bambu … @BBL X1C, else Generic …) for
# cool / supertack / engineering / smooth (hot) / textured. 0 = Bambu marks the plate as unsuitable.
BED_TEMPS: dict[str, tuple[int, int, int, int, int]] = {
    "PLA": (35, 45, 0, 55, 55),
    "PLA-CF": (45, 50, 0, 55, 55),
    "PETG": (0, 70, 70, 70, 70),
    "PETG-CF": (0, 70, 70, 70, 70),
    "PET-CF": (0, 80, 80, 100, 100),
    "ABS": (0, 0, 90, 90, 90),
    "ASA": (0, 0, 100, 100, 100),
    "TPU": (30, 0, 30, 35, 35),
    "PC": (0, 0, 110, 110, 110),
    "PA": (0, 0, 100, 100, 100),
    "PA-CF": (0, 0, 100, 100, 100),
    "PVA": (45, 35, 0, 55, 55),
    "HIPS": (0, 0, 90, 90, 90),
    "PP": (35, 0, 0, 55, 55),
}
# The hottest bed Bambu uses on a plate for any filament: what the plate is made for
PLATE_MAX = {p: max(row[i] for row in BED_TEMPS.values()) for i, p in enumerate(_PLATES)}
# Bambu Studio's Textured Cool Plate: Orca has no key of its own for it, it is a cool plate
_ALIAS = {"textured_cool": "cool"}


def _material(filament_type) -> str:
    t = str((filament_type[0] if filament_type else "") if isinstance(filament_type, list) else filament_type or "")
    t = t.upper().strip()
    if t == "PET":
        t = "PETG"
    return t if t in BED_TEMPS else base_material(t)


def _plate_of(key: str) -> str:
    return _ALIAS.get(p := key.removesuffix("_initial_layer").removesuffix("_plate_temp"), p)


def known(filament_type) -> bool:
    """Plateful knows Bambu's bed temperatures for the material (BED_TEMPS)."""
    return _material(filament_type) in BED_TEMPS


# textured and smooth PEI take the same temperatures in every profile: a missing one takes the other's
_SIBLING = {"textured": "hot", "hot": "textured"}


def default(filament_type, key: str) -> str | None:
    """Bambu's base value for a bed key (`supertack_plate_temp…`) and material; None if unknown or unsuitable (0)."""
    row = BED_TEMPS.get(_material(filament_type))
    plate = _plate_of(key)
    if not row or plate not in _PLATES:
        return None
    v = row[_PLATES.index(plate)]
    return str(v) if v else None


def _num(v) -> float | None:
    v = v[0] if isinstance(v, list) and v else v
    try:
        return float(str(v)) if v is not None and str(v) != "" else None
    except ValueError:
        return None


def _fmt(v: float) -> str:
    return str(int(v)) if v.is_integer() else str(v)


def _normal(get, filament_type) -> str:
    """The filament's bed temperature on its usual plate: the profile's textured value, else smooth, else Bambu's."""
    for k in ("textured_plate_temp", "hot_plate_temp"):
        if v := _num(get(k)):
            return _fmt(v)
    return default(filament_type, "textured_plate_temp") or str(temps(_material(filament_type))[2])


def resolve(get, filament_type, plate: str) -> tuple[dict[str, str], bool]:
    """Bed values for an Orca plate name: ({key: value} to write, plate unsuitable for the filament).
    get(key) gives the filament's current value (None if missing). Only keys that need a new value are returned."""
    keys = PLATE_TEMP_KEYS.get(plate)
    if not keys:
        return {}, False
    cur = {k: _num(get(k)) for k in keys}
    out: dict[str, str] = {}
    unsuitable = False
    for k, other in (keys, keys[::-1]):
        if cur[k]:
            continue
        if v := cur[other]:  # e.g. only the first layer is 0: use the value of the other layers
            out[k] = _fmt(v)
            continue
        sib = _SIBLING.get(_plate_of(k))
        if sib and (v := _num(get(k.replace(_plate_of(k), sib, 1)))):
            out[k] = _fmt(v)  # e.g. a printer with only a smooth plate (Snapmaker A350): textured 0, smooth 65
            continue
        if cur[k] is None:
            if d := default(filament_type, k):
                out[k] = d
                continue
            if not known(filament_type):  # no opinion on the plate: the filament's normal bed temperature
                out[k] = _normal(get, filament_type)
                continue
        unsuitable = True
        normal = float(_normal(get, filament_type))
        out[k] = _fmt(min(normal, PLATE_MAX.get(_plate_of(k), normal)))
    return out, unsuitable


def fill_profile(fd: dict, plate: str) -> bool:
    """Fill the bed keys of a flat filament profile for the plate (Orca name). True if the plate is unsuitable."""
    vals, bad = resolve(fd.get, fd.get("filament_type"), plate)
    for k, v in vals.items():
        old = fd.get(k)
        fd[k] = [v] * len(old) if isinstance(old, list) and old else [v]
    return bad


def fill_project(cfg: dict, plate: str) -> list[int]:
    """The same for the per-filament lists of a 3MF's project settings. Returns the unsuitable filaments (0-based)."""
    n = len(cfg.get("filament_settings_id", []) or cfg.get("filament_colour", []) or cfg.get("filament_type", []))
    types = cfg.get("filament_type") or []
    bad = []
    for i in range(n):

        def get(k, i=i):
            v = cfg.get(k)
            if isinstance(v, list):
                return v[i] if i < len(v) else None
            return v

        vals, unsuitable = resolve(get, types[i] if i < len(types) else "", plate)
        for k, v in vals.items():
            old = cfg.get(k)
            lst = list(old) if isinstance(old, list) else [str(old)] * n if old is not None else []
            lst += [""] * (n - len(lst))  # missing for the later filaments too: each one gets its own below
            lst[i] = v
            cfg[k] = lst
        if unsuitable:
            bad.append(i)
    return bad
