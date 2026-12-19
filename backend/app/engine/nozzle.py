"""Nozzle size and type: what the printer reports, what the user set, and what the slicer gets.

Orca knows the nozzle material (``nozzle_type``) and its hardness (``nozzle_hrc``); filaments carry
``required_nozzle_HRC`` (3 for normal filaments, 40 for carbon or glass fibre). Orca itself only warns
in its GUI, so Plateful checks this before slicing and shows a warning. High Flow nozzles are not
supported by this Orca version (no ``nozzle_volume_type``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from . import catalog, machines
from .profiles import ProfileError, first_value

# hardness as Orca's Bambu profiles use it
HRC = {"brass": 2, "stainless_steel": 20, "hardened_steel": 55}
TYPES = tuple(HRC)


def _num(v) -> float | None:
    try:
        return float(first_value(v))
    except (TypeError, ValueError):
        return None


def effective_type(settings: dict | None, state: Mapping[str, Any] | None) -> str | None:
    """Nozzle type for slicing: the printer setting, else what the printer reports, else None (= profile)."""
    t = (settings or {}).get("nozzle_type")
    if t in HRC:
        return t
    t = ((state or {}).get("nozzle") or {}).get("type")
    return t if t in HRC else None


def apply(machine: dict, ntype: str | None) -> None:
    """Write the nozzle type and hardness into a flat machine profile, keeping Orca's value shape."""
    if ntype not in HRC:
        return
    for key, val in (("nozzle_type", ntype), ("nozzle_hrc", str(HRC[ntype]))):
        cur = machine.get(key)
        machine[key] = [val] * max(1, len(cur)) if isinstance(cur, list) else val


def machine_hrc(machine: dict, ntype: str | None) -> int:
    if ntype in HRC:
        return HRC[ntype]
    hrc = _num(machine.get("nozzle_hrc"))
    if hrc:
        return int(hrc)
    return HRC.get(str(first_value(machine.get("nozzle_type")) or ""), 2)


# Orca's default for every filament is 3, which is not a real requirement (brass is 2); fibre-filled
# filaments need hardened steel, but generic profiles (Generic PA-CF) still say 3.
_NORMAL = 3
_FIBRE = re.compile(r"(?:^|[-_ ])(?:CF|GF)(?:$|[-_ 0-9])", re.I)


def required_hrc(f: dict) -> int:
    need = int(_num(f.get("required_nozzle_HRC")) or 0)
    names = [
        str(first_value(f.get("filament_type")) or ""),
        str(f.get("name") or ""),
        str(first_value(f.get("filament_settings_id")) or ""),
    ]
    if any(_FIBRE.search(n) for n in names):
        need = max(need, 40)
    return need


def abrasive(filaments: list[dict], machine: dict, ntype: str | None) -> list[int]:
    """Indexes of filaments that need a harder nozzle than the printer has."""
    hrc = machine_hrc(machine, ntype)
    return [i for i, f in enumerate(filaments) if required_hrc(f or {}) > max(hrc, _NORMAL)]


def _flat(lib, m: dict) -> dict:
    return m.get("machine_flat") or lib.flat("machine", m["machine"], m["vendor"])


def variant(lib, model_id: str, diameter: str | None) -> str | None:
    """Model id of the same printer with this nozzle diameter, or None (same size, unknown, own profile)."""
    d = _num(diameter)
    if not d or model_id.startswith(machines.USER):
        return None
    try:
        m = catalog.model(model_id)
        flat = _flat(lib, m)
    except (KeyError, ProfileError):
        return None
    cur = _num(flat.get("nozzle_diameter"))
    if cur is not None and abs(cur - d) < 0.001:
        return None
    printer = str(flat.get("printer_model") or "")
    if not printer:
        return None
    builtin = {mm["machine"]: k for k, mm in catalog.MODELS.items()}
    for x in machines.machine_list(lib):
        if (
            x["vendor"] == m["vendor"]
            and x["model"] == printer
            and _num(x["nozzle"]) is not None
            and abs(_num(x["nozzle"]) - d) < 0.001
        ):
            return builtin.get(x["label"], x["id"])
    return None
