"""QIDI Box (Plus4, Q2, Max4) on stock firmware: the lanes and their filament.

The printer keeps them in Klipper's `save_variables`, four lanes per box, counted across the boxes:
`box_count`, `enable_box`, `slot<n>` (0 = empty, 2 = loaded), `filament_slot<n>`, `color_slot<n>`,
`vendor_slot<n>` and `value_t<t>` = "slot<n>" (tool T<t> prints from lane n).
The numbers are looked up in `config/officiall_filas_list.cfg` on the printer.
"""
from __future__ import annotations

import configparser

FILAS_URL = "/server/files/config/officiall_filas_list.cfg"
MAX_TOOLS = 16


def _int(v, default: int = 0) -> int:
    try:
        return int(str(v).strip().strip("'\""))
    except (TypeError, ValueError):
        return default


def box_count(variables: dict) -> int:
    """Number of boxes in use, 0 = none or switched off."""
    if _int(variables.get("enable_box")) != 1:
        return 0
    return max(0, min(4, _int(variables.get("box_count"))))


def parse_filas(text: str) -> dict:
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read_string(text)
    except configparser.Error:
        return {}
    out = {"types": {}, "colors": {}, "vendors": {}}
    for name in cp.sections():
        if name.startswith("fila") and name[4:].isdigit():
            out["types"][int(name[4:])] = cp[name].get("type") or cp[name].get("filament")
    for section, key in (("colordict", "colors"), ("vendor_list", "vendors")):
        if cp.has_section(section):
            out[key] = {_int(k, -1): v.strip() for k, v in cp[section].items()}
    return out


def tools(variables: dict, filas: dict) -> list[dict]:
    out = []
    for i in range(box_count(variables) * 4):
        material = (filas.get("types") or {}).get(_int(variables.get(f"filament_slot{i}")))
        color = (filas.get("colors") or {}).get(_int(variables.get(f"color_slot{i}")))
        state = variables.get(f"slot{i}")
        empty = _int(state) == 0 if state is not None else _int(variables.get(f"filament_slot{i}")) == 0
        out.append({
            "index": i,
            "label": f"{i // 4 + 1}{'ABCD'[i % 4]}",
            "type": None if empty or not material else material.upper(),
            "sub_type": None,
            "vendor": None if empty else (filas.get("vendors") or {}).get(_int(variables.get(f"vendor_slot{i}"), -1)),
            "color": None if empty or not color else color.upper()[:7],
            "empty": empty,
            "detected": not empty,
            # None, not False: the printer loads a lane itself when the print asks for it
            "loaded": True if _int(state) == 2 else None,
            "remain": None, "spool_id": None, "card_uid": None, "weight": None,
        })
    return out


def map_commands(mapping: list[int]) -> list[str]:
    """G-code that tells the printer which lane each filament of the print comes from."""
    return [f"SAVE_VARIABLE VARIABLE=value_t{i} VALUE=\"'slot{lane}'\""
            for i, lane in enumerate(mapping[:MAX_TOOLS]) if lane is not None and lane >= 0]
