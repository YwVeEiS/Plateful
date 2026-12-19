"""Which loaded filament fits a wished one: same material, similar colour (queue across printers, orders.py).

Python port of `autoMapping`/`colorDistance` in the web app (frontend/src/lib/printers.svelte.js): the same colour
distance ("redmean") and the same material rule (catalog.TYPE_ALIASES, first word of the type). On top the queue
knows three colour modes per order:

    similar  material equal, colour within SIMILAR (the default)
    exact    material equal, colour within EXACT (printers report the same spool with tiny differences)
    any      material equal, colour doesn't matter; tools with unknown filament count too
"""

from __future__ import annotations

import math
import re

from ..engine.catalog import TYPE_ALIASES
from .types import JSON, Tool

MODES = ("similar", "any", "exact")
SIMILAR = 130.0  # e.g. white ↔ light grey, red ↔ dark red; not red ↔ orange or black ↔ dark grey
EXACT = 15.0
EXTERNAL = 254  # Bambu's external spool: can't be mixed with the AMS in a multi-colour print
_FIBRE = re.compile(r"(?:^|[-_ ])(?:CF|GF)(?:$|[-_ 0-9])", re.I)


def norm_type(t: str | None) -> str:
    s = re.split(r"[\s-]", str(t or "").upper().strip())[0]
    return TYPE_ALIASES.get(s, s)


def needs_hardened(t: str | None) -> bool:
    """Carbon or glass fibre filled material (PA-CF, PET-CF, …): only on a hardened nozzle."""
    return bool(_FIBRE.search(str(t or "")))


def _rgb(hexcolor: str | None) -> tuple[int, int, int] | None:
    h = str(hexcolor or "").lstrip("#")
    if len(h) < 6:
        return None
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return None


def color_distance(a: str | None, b: str | None) -> float:
    """Distance of two colours (roughly perceptual, "redmean"); 1e9 when one is unknown."""
    x, y = _rgb(a), _rgb(b)
    if not x or not y:
        return 1e9
    r = (x[0] + y[0]) / 2
    d = [x[i] - y[i] for i in range(3)]
    return math.sqrt((2 + r / 256) * d[0] ** 2 + 4 * d[1] ** 2 + (2 + (255 - r) / 256) * d[2] ** 2)


def usable(tools: list[Tool]) -> list[Tool]:
    """Tools that have something in them (like usableTools in the web app); spools not fed in (U1) are left out:
    the printer couldn't start with them."""
    return [t for t in tools or [] if not t.get("empty") and t.get("loaded") is not False]


def tool_fits(want: JSON, tool: Tool, mode: str) -> float | None:
    """Score (lower is better) of a tool for one wished filament, None if it doesn't fit."""
    w_type, t_type = norm_type(want.get("type")), norm_type(tool.get("type"))
    if not t_type and not tool.get("color"):
        return 0.0 if mode == "any" else None  # filament unknown (other Klipper printers): only "any"
    if w_type and t_type and w_type != t_type:
        return None
    if w_type and not t_type and mode != "any":
        return None
    if mode == "any" or not want.get("color"):
        return 0.0
    d = color_distance(want.get("color"), tool.get("color"))
    limit = EXACT if mode == "exact" else SIMILAR
    return d if d <= limit else None


def fit(wants: list[JSON], tools: list[Tool], mode: str) -> tuple[list[int], float] | None:
    """Mapping (tool index per wished filament) and total score for a printer, or None if a filament is missing.
    Several filaments may share one tool when they want the same colour."""
    wants = wants or [{}]
    pool = usable(tools)
    if len(wants) > 1 and any(t["index"] != EXTERNAL for t in pool):
        pool = [t for t in pool if t["index"] != EXTERNAL]
    if not pool:
        # no tool information at all (e.g. a Klipper printer without filament sensors): only "any"
        if mode == "any" and not tools:
            return [0] * len(wants), 0.0
        return None
    mapping, total = [], 0.0
    for w in wants:
        best = None
        for t in pool:
            s = tool_fits(w, t, mode)
            if s is not None and (best is None or s < best[1]):
                best = (t["index"], s)
        if best is None:
            return None
        mapping.append(best[0])
        total += best[1]
    return mapping, total


def missing(wants: list[JSON], tools: list[Tool], mode: str) -> JSON | None:
    """First wished filament no tool can give (for "no printer has PETG loaded")."""
    pool = usable(tools)
    if not tools and mode == "any":
        return None
    for w in wants or [{}]:
        if not any(tool_fits(w, t, mode) is not None for t in pool):
            return {"type": norm_type(w.get("type")) or None, "color": w.get("color")}
    return None
