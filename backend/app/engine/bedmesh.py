"""Adaptive bed mesh (Klipper): probe only where the first layer lies.

The start G-code of Klipper printers (Snapmaker U1) probes the whole bed with `BED_MESH_CALIBRATE PROBE_COUNT=11,11`.
`adapt()` rewrites each such line of the sliced G-code to the first layer's area: `MESH_MIN`/`MESH_MAX` from the
bounding box of the first layer's extrusions (skirt, brim and prime tower included) plus a margin, limited to the
probeable bed, and a `PROBE_COUNT` that fits the size. Other parameters (`Z_OFFSET=…`) stay.
Explicit limits instead of `ADAPTIVE=1`: not every Klipper fork knows that.
"""

from __future__ import annotations

import math
import re

MARGIN = 5.0  # mm around the first layer
MIN_SIZE = 30.0  # mm per axis at least
EDGE = 10.0  # mm the probe keeps from the bed's edges (the printer's own mesh limits aren't known here)
SPACING = 25.0  # mm between probe points, about
MIN_POINTS, MAX_POINTS = 3, 11

_LINE = re.compile(rb"^[ \t]*BED_MESH_CALIBRATE\b[^\r\n]*", re.M | re.I)
_LAYER = re.compile(rb"^;\s*(?:LAYER_CHANGE|CHANGE_LAYER)\b", re.M)
_AREA = re.compile(rb"^;\s*printable_area\s*=\s*([^\r\n]+)", re.M)
_WORD = re.compile(r"([A-Za-z])\s*(-?\d*\.?\d+)")
_DROP = {"MESH_MIN", "MESH_MAX", "PROBE_COUNT", "ADAPTIVE", "ADAPTIVE_MARGIN", "MESH_ORIGIN", "MESH_RADIUS"}

Box = tuple[float, float, float, float]  # x0, y0, x1, y1


def printable_area(data: bytes) -> Box | None:
    """The bed from the G-code's config block (`; printable_area = 0x0,270x0,…`)."""
    found = list(_AREA.finditer(data))
    if not found:
        return None
    m = found[-1]  # the config block is at the end
    try:
        pts = [tuple(float(v) for v in p.split(b"x")) for p in m[1].split(b",")]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    except (ValueError, IndexError):
        return None
    if max(xs) - min(xs) <= 0 or max(ys) - min(ys) <= 0:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def first_layer_box(data: bytes) -> Box | None:
    """Bounding box of the first layer's extrusions (between the first and the second layer change)."""
    first = _LAYER.search(data)
    if not first:
        return None
    second = _LAYER.search(data, first.end())
    st = _Moves()
    st.run(data[: first.start()], None)  # before the first layer: only the position and the modes
    box: list[float] = []
    st.run(data[first.start() : second.start() if second else len(data)], box)
    return (box[0], box[1], box[2], box[3]) if box else None


class _Moves:
    """Position and modes of a G-code stream; extrusions with movement widen `box` [x0, y0, x1, y1]."""

    def __init__(self) -> None:
        self.x = self.y = self.e = 0.0
        self.rel_xy = self.rel_e = False

    def run(self, chunk: bytes, box: list[float] | None) -> None:
        for raw in chunk.split(b"\n"):
            line = raw.split(b";", 1)[0].strip().decode("ascii", "replace")
            if not line:
                continue
            cmd = line.split(None, 1)[0].upper()
            if cmd in ("M82", "M83"):
                self.rel_e = cmd == "M83"
            elif cmd in ("G90", "G91"):
                self.rel_xy = self.rel_e = cmd == "G91"
            elif cmd in ("G0", "G1", "G2", "G3", "G92"):
                self._move(cmd, {k.upper(): float(v) for k, v in _WORD.findall(line[len(cmd) :])}, box)

    def _move(self, cmd: str, w: dict[str, float], box: list[float] | None) -> None:
        if cmd == "G92":
            self.x, self.y, self.e = w.get("X", self.x), w.get("Y", self.y), w.get("E", self.e)
            return
        nx = self.x + w.get("X", 0.0) if self.rel_xy else w.get("X", self.x)
        ny = self.y + w.get("Y", 0.0) if self.rel_xy else w.get("Y", self.y)
        de = w.get("E", 0.0) if self.rel_e else w.get("E", self.e) - self.e
        if not self.rel_e:
            self.e = w.get("E", self.e)
        if box is not None and cmd != "G0" and de > 0 and (nx, ny) != (self.x, self.y):
            for px, py in ((self.x, self.y), (nx, ny)):
                if not box:
                    box.extend((px, py, px, py))
                box[0], box[1] = min(box[0], px), min(box[1], py)
                box[2], box[3] = max(box[2], px), max(box[3], py)
        self.x, self.y = nx, ny


def _axis(lo: float, hi: float, bed_lo: float, bed_hi: float) -> tuple[float, float, int]:
    """One axis: margin, minimum size, then into the bed: shifted inwards, cut only where the bed is smaller."""
    lo, hi = lo - MARGIN, hi + MARGIN
    if hi - lo < MIN_SIZE:
        mid = (lo + hi) / 2
        lo, hi = mid - MIN_SIZE / 2, mid + MIN_SIZE / 2
    if hi - lo >= bed_hi - bed_lo:
        lo, hi = bed_lo, bed_hi
    elif lo < bed_lo:
        lo, hi = bed_lo, hi + (bed_lo - lo)
    elif hi > bed_hi:
        lo, hi = lo - (hi - bed_hi), bed_hi
    lo, hi = max(bed_lo, math.floor(lo * 10) / 10), min(bed_hi, math.ceil(hi * 10) / 10)
    points = max(MIN_POINTS, min(MAX_POINTS, round((hi - lo) / SPACING) + 1))
    return lo, hi, points


def mesh_area(box: Box, bed: Box) -> tuple[Box, tuple[int, int]]:
    """Probe area and points for the first layer's box on this bed."""
    bx0, by0, bx1, by1 = bed[0] + EDGE, bed[1] + EDGE, bed[2] - EDGE, bed[3] - EDGE
    x0, x1, nx = _axis(box[0], box[2], bx0, bx1)
    y0, y1, ny = _axis(box[1], box[3], by0, by1)
    return (x0, y0, x1, y1), (nx, ny)


def _fmt(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def rewrite_line(line: str, area: Box, count: tuple[int, int]) -> str:
    """`BED_MESH_CALIBRATE …` with the area and points; other parameters stay, in their order."""
    parts = line.strip().split()
    keep = [p for p in parts[1:] if p.split("=", 1)[0].upper() not in _DROP]
    x0, y0, x1, y1 = area
    new = [
        f"MESH_MIN={_fmt(x0)},{_fmt(y0)}",
        f"MESH_MAX={_fmt(x1)},{_fmt(y1)}",
        f"PROBE_COUNT={count[0]},{count[1]}",
    ]
    return " ".join([parts[0], *new, *keep])


def adapt(data: bytes, bed: Box | None = None) -> bytes:
    """The G-code with every BED_MESH_CALIBRATE limited to the first layer. Unchanged if there's no such line,
    no first layer or no bed. `bed`: if the G-code has no printable_area (x0, y0, x1, y1)."""
    if not _LINE.search(data):
        return data
    bed = printable_area(data) or bed
    box = first_layer_box(data)
    if not bed or not box:
        return data
    area, count = mesh_area(box, bed)
    return _LINE.sub(lambda m: rewrite_line(m[0].decode("ascii", "replace"), area, count).encode(), data)
