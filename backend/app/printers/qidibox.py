"""QIDI Box (QIDI Plus4, Q2, Max4 on stock Klipper firmware): the lanes, their filament and the mapping.

EXPERIMENTAL: built from the stock firmware's files, not yet tried on a real printer. Based on the work in
the community pull request #102 (qidibox.py and its tests), adapted to the WebSocket state.

The printer keeps the box in Klipper's `save_variables` (a Klipper object, so it arrives over the WebSocket
subscription like everything else), four lanes per box, counted across the boxes:
`enable_box` (1 = in use), `box_count`, `slot<n>` (0 = empty, 1 = filament in the lane, 2 = loaded in the
head), `filament_slot<n>`, `color_slot<n>`, `vendor_slot<n>` (numbers into the printer's filament list) and
`value_t<t>` = "slot<n>": tool T<t> of the G-code prints from lane n.
The numbers are looked up in `config/officiall_filas_list.cfg` (sic) on the printer.

The mapping is set with SAVE_VARIABLE before the start: Klipper writes it to the printer's variables file,
so it stays after the print (also for prints started on the printer's screen) until something sets it again.
"""

from __future__ import annotations

import configparser

from .types import JSON, Tool

# officiall_filas_list.cfg: "types" | "colors" | "vendors" → number → value
Filas = dict[str, dict[int, str]]

FILAS_URL = "/server/files/config/officiall_filas_list.cfg"
LANES_PER_BOX = 4
MAX_BOXES = 4
MAX_TOOLS = 16  # value_t0 … value_t15


def _int(v: object, default: int = 0) -> int:
    try:
        return int(str(v).strip().strip("'\""))
    except (TypeError, ValueError):
        return default


def box_count(variables: JSON) -> int:
    """Number of boxes in use; 0 = no box, switched off or not a QIDI printer."""
    if not isinstance(variables, dict) or _int(variables.get("enable_box")) != 1:
        return 0
    return max(0, min(MAX_BOXES, _int(variables.get("box_count"))))


def parse_filas(text: str) -> Filas:
    """officiall_filas_list.cfg → {"types": {n: "PLA"}, "colors": {n: "#RRGGBB"}, "vendors": {n: "QIDI"}}."""
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cp.read_string(text)
    except configparser.Error:
        return {}
    out: Filas = {"types": {}, "colors": {}, "vendors": {}}
    for name in cp.sections():
        if name.startswith("fila") and name[4:].isdigit():
            t = cp[name].get("type") or cp[name].get("filament")
            if t:
                out["types"][int(name[4:])] = t.strip()
    for section, key in (("colordict", "colors"), ("vendor_list", "vendors")):
        if cp.has_section(section):
            out[key] = {_int(k, -1): v.strip() for k, v in cp[section].items() if v.strip()}
    return out


def _color(v: str | None) -> str | None:
    v = (v or "").strip().lstrip("#")
    if len(v) < 6 or any(c not in "0123456789abcdefABCDEF" for c in v[:6]):
        return None
    return "#" + v[:6].upper()


def label(i: int) -> str:
    """Lane i as the printer's screen names it: 1A … 1D, 2A …"""
    return f"{i // LANES_PER_BOX + 1}{'ABCD'[i % LANES_PER_BOX]}"


def tools(variables: JSON, filas: Filas) -> list[Tool]:
    """One tool per lane, in the form of the adapters' state["tools"]."""
    out: list[Tool] = []
    types, colors, vendors = (filas.get(k) or {} for k in ("types", "colors", "vendors"))
    for i in range(box_count(variables) * LANES_PER_BOX):
        state = variables.get(f"slot{i}")
        fil = _int(variables.get(f"filament_slot{i}"))
        empty = _int(state) == 0 if state is not None else fil == 0
        material = types.get(fil)
        out.append(
            {
                "index": i,
                "label": label(i),
                "type": None if empty or not material else material.upper(),
                "sub_type": None,
                "vendor": None if empty else vendors.get(_int(variables.get(f"vendor_slot{i}"), -1)),
                "color": None if empty else _color(colors.get(_int(variables.get(f"color_slot{i}"), -1))),
                "empty": empty,
                "detected": not empty,
                # None, not False: the printer loads a lane itself when the print asks for it
                "loaded": True if _int(state) == 2 else None,
                "remain": None,
                "spool_id": None,
                "card_uid": None,
                "weight": None,
            }
        )
    return out


def map_commands(mapping: list[int]) -> list[str]:
    """G-code that tells the printer which lane each filament of the print comes from:
    mapping[i] = lane for filament (tool) i, -1 = unused (left as it is)."""
    return [
        f"SAVE_VARIABLE VARIABLE=value_t{i} VALUE=\"'slot{lane}'\""
        for i, lane in enumerate(mapping[:MAX_TOOLS])
        if lane is not None and lane >= 0
    ]
