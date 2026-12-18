"""Objects on a plate, read from the G-code, for skipping them before or during a print.

Klipper (Orca with "label objects"): `EXCLUDE_OBJECT_DEFINE NAME=… CENTER=… POLYGON=[[x,y],…]` at the top.
Bambu: `; start printing object, unique label id: N` … `; stop printing object, …` around each object's
moves, the name in the line `; printing object NAME id:… copy …` before it. The printer skips by that id
(MQTT `skip_objects`). The outline is the convex hull of the object's first-layer extrusions.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

_DEFINE = re.compile(r"^EXCLUDE_OBJECT_DEFINE\s+NAME=(\S+)(?:.*?\bPOLYGON=(\[\[.*\]\]))?", re.I)
_START = re.compile(r"^; start printing object, unique label id: (\d+)")
_STOP = re.compile(r"^; stop printing object, unique label id: (\d+)")
_NAME = re.compile(r"^; printing object (.+?) id:\S+ copy (\d+)")
_LAYER = re.compile(r"^(;LAYER_CHANGE|; CHANGE_LAYER)")
_AXIS = re.compile(r"([XYE])(-?\d*\.?\d+)")
_PLATE_GCODE = re.compile(r"^Metadata/plate_\d+\.gcode$")
CACHE = "objects.json"


def pretty(name: str) -> str:
    """Orca's Klipper label "Cube.stl_3_id_0_copy_1" → "Cube.stl_3 (2)"."""
    m = re.fullmatch(r"(.+)_id_\d+_copy_(\d+)", name, re.I)
    if not m:
        return name
    return m[1] if m[2] == "0" else f"{m[1]} ({int(m[2]) + 1})"


def _lines(path: Path):
    if path.name.endswith(".3mf"):
        with zipfile.ZipFile(path) as z:
            name = next((n for n in z.namelist() if _PLATE_GCODE.match(n)), None)
            if not name:
                return
            with z.open(name) as f:
                yield from io.TextIOWrapper(f, encoding="utf-8", errors="replace")
    else:
        with open(path, encoding="utf-8", errors="replace") as f:
            yield from f


def _hull(points: list[tuple[float, float]]) -> list[list[float]]:
    pts = sorted(set(points))
    if len(pts) < 3:
        return [[round(x, 1), round(y, 1)] for x, y in pts]

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return [[round(x, 1), round(y, 1)] for x, y in lower[:-1] + upper[:-1]]


def read(path: Path) -> list[dict]:
    """[{"id", "name", "polygon": [[x, y], …]}] in printing order; empty if the G-code doesn't label objects."""
    klipper: list[dict] = []
    bambu: dict[str, dict] = {}
    points: dict[str, list[tuple[float, float]]] = {}
    finished: set[str] = set()  # objects whose first block (first layer) is done
    cur = None
    name = None
    x = y = 0.0
    layers_with_objects = 0
    for line in _lines(path):
        if line.startswith("EXCLUDE_OBJECT_DEFINE"):
            m = _DEFINE.match(line)
            if m:
                poly = []
                try:
                    poly = [[round(float(a), 1), round(float(b), 1)] for a, b in json.loads(m[2])] if m[2] else []
                except (ValueError, TypeError):
                    pass
                klipper.append({"id": m[1], "name": pretty(m[1]), "polygon": poly})
            continue
        if klipper and line.startswith("EXCLUDE_OBJECT_START"):
            break  # all defined, they come before the first object
        if line[0] == ";":
            if _LAYER.match(line):
                if bambu:
                    layers_with_objects += 1
                    if layers_with_objects >= 2:
                        break
                continue
            m = _NAME.match(line)
            if m:
                name = m[1] if m[2] == "0" else f"{m[1]} ({int(m[2]) + 1})"
                continue
            m = _START.match(line)
            if m:
                cur = m[1]
                if cur not in bambu:
                    bambu[cur] = {"id": cur, "name": name or f"#{cur}", "polygon": []}
                    points[cur] = []
                if cur in finished:
                    cur = None
                continue
            m = _STOP.match(line)
            if m:
                if cur:
                    finished.add(cur)
                cur = None
            continue
        if line.startswith(("G1 ", "G0 ", "G2 ", "G3 ")):
            vals = dict(_AXIS.findall(line.split(";", 1)[0]))
            nx = float(vals["X"]) if "X" in vals else x
            ny = float(vals["Y"]) if "Y" in vals else y
            if cur and float(vals.get("E", 0) or 0) > 0:
                points[cur] += [(x, y), (nx, ny)]
            x, y = nx, ny
    if klipper:
        return klipper
    for oid, obj in bambu.items():
        obj["polygon"] = _hull(points[oid])
    return list(bambu.values())


def for_slice(slice_dir: Path, output: str) -> list[dict]:
    """Objects of a slice result, cached next to it."""
    cache = slice_dir / CACHE
    try:
        return json.loads(cache.read_text())
    except (OSError, ValueError):
        pass
    path = slice_dir / output
    if not output or not path.exists():
        return []
    objs = read(path)
    try:
        cache.write_text(json.dumps(objs))
    except OSError:
        pass
    return objs
