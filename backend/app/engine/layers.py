"""Layer preview: G-code → compact binary file with the printed segments per layer.

Format (little endian), so the web app can put it into Three.js buffers without conversion:

    4 Byte   "PLL2"
    uint32   number of layers L
    uint32   number of segments N
    L ×      float32 z, uint32 first segment of this layer
    N × 4    int16 x0, y0, x1, y1 in 1/100 mm
    N        uint8 Art (TYPES)
    N        uint8 tool (filament index)
    uint8    number of colours C, then C × RGB (from `filament_colour` in the G-code, index = tool)

Only print moves within layers (without start and end G-code, without travel moves).
Understands the markers of Orca (`;LAYER_CHANGE`, `;Z:`, `;TYPE:`) and Bambu
(`; CHANGE_LAYER`, `; Z_HEIGHT:`, `; FEATURE:`); arcs G2/G3 are split into short segments.
"""

from __future__ import annotations

import math
import re
import struct
from array import array
from pathlib import Path

TYPES = [
    "Outer wall",
    "Inner wall",
    "Overhang wall",
    "Sparse infill",
    "Internal solid infill",
    "Top surface",
    "Bottom surface",
    "Bridge",
    "Gap infill",
    "Ironing",
    "Support",
    "Skirt",
    "Prime tower",
    "Other",
]
_TYPE_ALIAS = {
    "internal bridge": "Bridge",
    "support interface": "Support",
    "support transition": "Support",
    "brim": "Skirt",
    "wipe tower": "Prime tower",
}
_TYPE_INDEX = {t.lower(): i for i, t in enumerate(TYPES)}
_SKIP_TYPES = {"custom"}

_COLOUR = re.compile(r"#([0-9a-fA-F]{6})")
_WORD = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")
_ARC_STEP = math.radians(12)
MAGIC = b"PLL2"
_LIMIT = 327.0  # int16 in 1/100 mm
_MIN_SEG = 0.3  # mm: shorter pieces are merged with the next one
_STRAIGHT = 0.01  # mm deviation per mm: counts as straight on


def _type_index(name: str) -> int | None:
    n = name.strip().lower()
    if n in _SKIP_TYPES:
        return None
    n = _TYPE_ALIAS.get(n, n).lower()
    return _TYPE_INDEX.get(n, len(TYPES) - 1)


def parse(path: Path) -> bytes:
    layers_z: list[float] = []
    layers_start: list[int] = []
    coords = array("h")
    kinds = array("B")
    tools = array("B")

    x = y = z = 0.0
    absolute = True
    abs_e = False
    last_e = 0.0
    kind: int | None = None
    tool = 0
    in_layer = False
    pending_z = False

    colours: list[bytes] = []
    last = {"end": None, "len": 0.0, "dir": (0.0, 0.0)}

    def add(x0: float, y0: float, x1: float, y1: float) -> None:
        if not (-_LIMIT < x0 < _LIMIT and -_LIMIT < y0 < _LIMIT and -_LIMIT < x1 < _LIMIT and -_LIMIT < y1 < _LIMIT):
            return
        t = tool if tool < 255 else 254
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy)
        if ln == 0:
            return
        # continuation of the same line: straight on, or the last piece is very short → extend
        if (
            last["end"] == (x0, y0, kind, t, len(layers_start))
            and len(kinds) > 0
            and (last["len"] < _MIN_SEG or abs(last["dir"][0] * dy - last["dir"][1] * dx) < _STRAIGHT)
        ):
            sx, sy = coords[-4] / 100, coords[-3] / 100
            coords[-2], coords[-1] = round(x1 * 100), round(y1 * 100)
            nl = math.hypot(x1 - sx, y1 - sy) or 1e-9
            last.update(end=(x1, y1, kind, t, len(layers_start)), len=nl, dir=((x1 - sx) / nl, (y1 - sy) / nl))
            return
        coords.extend((round(x0 * 100), round(y0 * 100), round(x1 * 100), round(y1 * 100)))
        kinds.append(kind)
        tools.append(t)
        last.update(end=(x1, y1, kind, t, len(layers_start)), len=ln, dir=(dx / ln, dy / ln))

    def new_layer(height: float | None) -> None:
        nonlocal in_layer, pending_z
        in_layer = True
        layers_z.append(height if height is not None else z)
        layers_start.append(len(kinds))
        pending_z = height is None

    with open(path, encoding="utf-8", errors="replace") as f:
        for raw in f:
            if raw[0] == ";":
                c = raw[1:].strip()
                if c in ("LAYER_CHANGE", "CHANGE_LAYER"):
                    new_layer(None)
                elif c.startswith("Z:") or c.startswith("Z_HEIGHT:"):
                    if pending_z and layers_z:
                        try:
                            layers_z[-1] = float(c.split(":", 1)[1])
                        except ValueError:
                            pass
                        pending_z = False
                elif c.startswith("TYPE:") or c.startswith("FEATURE:"):
                    kind = _type_index(c.split(":", 1)[1])
                elif c.startswith("filament_colour =") and not colours:
                    colours = [bytes.fromhex(h) for h in _COLOUR.findall(c.split("=", 1)[1])[:255]]
                continue
            line = raw.split(";", 1)[0].strip()
            if not line:
                continue
            cmd = line.split(None, 1)[0].upper()
            if cmd in ("G0", "G1", "G2", "G3"):
                w = {k: float(v) for k, v in _WORD.findall(line[len(cmd) :].upper())}
                nx = (w["X"] if absolute else x + w["X"]) if "X" in w else x
                ny = (w["Y"] if absolute else y + w["Y"]) if "Y" in w else y
                if "Z" in w:
                    z = w["Z"] if absolute else z + w["Z"]
                extruding = False
                if "E" in w:
                    e = w["E"]
                    extruding = (e - last_e) > 0 if abs_e else e > 0
                    if abs_e:
                        last_e = e
                if extruding and in_layer and kind is not None and cmd != "G0":
                    if cmd == "G1":
                        if nx != x or ny != y:
                            add(x, y, nx, ny)
                    else:
                        cx, cy = x + w.get("I", 0.0), y + w.get("J", 0.0)
                        r = math.hypot(x - cx, y - cy)
                        a0 = math.atan2(y - cy, x - cx)
                        a1 = math.atan2(ny - cy, nx - cx)
                        if cmd == "G2":  # clockwise
                            sweep = a0 - a1
                            if sweep <= 1e-9:
                                sweep += 2 * math.pi
                            sweep = -sweep
                        else:
                            sweep = a1 - a0
                            if sweep <= 1e-9:
                                sweep += 2 * math.pi
                        n = max(2, math.ceil(abs(sweep) / _ARC_STEP))
                        px, py = x, y
                        for i in range(1, n + 1):
                            a = a0 + sweep * i / n
                            qx, qy = (nx, ny) if i == n else (cx + r * math.cos(a), cy + r * math.sin(a))
                            add(px, py, qx, qy)
                            px, py = qx, qy
                x, y = nx, ny
            elif cmd == "G90":
                absolute = True
            elif cmd == "G91":
                absolute = False
            elif cmd == "M82":
                abs_e = True
            elif cmd == "M83":
                abs_e = False
            elif cmd == "G92":
                w = {k: float(v) for k, v in _WORD.findall(line[3:].upper())}
                if "E" in w:
                    last_e = w["E"]
                if "X" in w:
                    x = w["X"]
                if "Y" in w:
                    y = w["Y"]
                if "Z" in w:
                    z = w["Z"]
            elif cmd[0] == "T" and cmd[1:].isdigit():
                n = int(cmd[1:])
                if n < 64:  # T1000, T255 … are not tools on Bambu
                    tool = n
            elif cmd == "M620":
                m = re.match(r"M620\s+S(\d+)A", line)
                if m and int(m.group(1)) < 64:
                    tool = int(m.group(1))

    # drop empty layers at the end (end G-code)
    while layers_start and layers_start[-1] >= len(kinds):
        layers_start.pop()
        layers_z.pop()

    out = bytearray(MAGIC)
    out += struct.pack("<II", len(layers_z), len(kinds))
    for zz, s in zip(layers_z, layers_start):
        out += struct.pack("<fI", zz, s)
    out += (
        coords.tobytes()
        if coords.itemsize == 2 and struct.pack("=h", 1) == struct.pack("<h", 1)
        else struct.pack(f"<{len(coords)}h", *coords)
    )
    out += kinds.tobytes()
    out += tools.tobytes()
    out.append(len(colours))
    for c in colours:
        out += c
    return bytes(out)


def cached(gcode: Path, cache: Path) -> bytes:
    if cache.exists() and cache.stat().st_mtime >= gcode.stat().st_mtime:
        data = cache.read_bytes()
        if data[:4] == MAGIC:
            return data
    data = parse(gcode)
    cache.write_bytes(data)
    return data
