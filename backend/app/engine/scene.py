"""Editing in 3D: read the objects of a plate and write an edited scene for the engine.

An edit is a list of entries `{"src": n, "m": [12 numbers]}`:
- `src` is always 0 for STL/OBJ (the one mesh), for 3MF the number of the build item in the file.
- `m` is the 3MF transform (m00 m01 m02 m10 m11 m12 m20 m21 m22 m30 m31 m32, row vectors)
  in bed coordinates of the chosen plate: x/y in mm from the front left corner, z = 0 on the bed.
  For STL/OBJ it applies to the raw coordinates of the mesh, for 3MF it replaces the item's transform.
Several entries with the same source are copies; whatever is missing is removed.

Orca lays out the plates of a project side by side: plate i (0-based) starts at
x = (i % columns) · 1.2 · bed width, y = −(i // columns) · 1.2 · bed depth, columns = ⌈√number of plates⌉.
An edited 3MF only has one plate left (the chosen one, now plate 1).
"""

from __future__ import annotations

import base64
import math
import re
import struct
import zipfile
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET

from . import adaptive, files3d

MAX_ITEMS = 100
MAX_SCALE = 50.0
_MODEL = "3D/3dmodel.model"
_ITEM = re.compile(r"<item\b[^>]*?/>|<item\b[^>]*?>.*?</item>", re.S)
_BUILD = re.compile(r"(<build\b[^>]*>)(.*?)(</build>)", re.S)


class EditError(ValueError):
    pass


# --- Check an edit ----------------------------------------------------------------------------


def clean_edit(edit, n_sources: int) -> list[dict] | None:
    """Checks an edit from the web app; None = not edited."""
    if edit is None:
        return None
    if not isinstance(edit, list) or not edit:
        raise EditError("edit_empty")
    if len(edit) > MAX_ITEMS:
        raise EditError("edit_too_many")
    out = []
    for e in edit:
        if not isinstance(e, dict):
            raise EditError("edit_invalid")
        src, m = e.get("src"), e.get("m")
        if not isinstance(src, int) or isinstance(src, bool) or not 0 <= src < n_sources:
            raise EditError("edit_invalid")
        if not isinstance(m, list) or len(m) != 12:
            raise EditError("edit_invalid")
        try:
            m = [float(v) for v in m]
        except (TypeError, ValueError):
            raise EditError("edit_invalid") from None
        if not all(math.isfinite(v) for v in m) or any(abs(v) > 10000 for v in m[9:]):
            raise EditError("edit_invalid")
        # scale per axis = length of the rows
        for r in range(3):
            s = math.sqrt(m[3 * r] ** 2 + m[3 * r + 1] ** 2 + m[3 * r + 2] ** 2)
            if not 1e-3 < s < MAX_SCALE:
                raise EditError("edit_scale")
        out.append({"src": src, "m": m})
    return out


# --- Malen (M5) -------------------------------------------------------------------------------------
# Orca stores painting per triangle as a subdivision tree of 4-bit values (hex, reversed order).
# We only write leaves (no subdivision): low 2 bits 0, high 2 bits state; from 3 on as 0b1100 + nibble (state − 3).
PAINT_ATTR = {"color": "paint_color", "supports": "paint_supports", "seam": "paint_seam"}
PAINT_MAX = {"color": 16, "supports": 2, "seam": 2}
MAX_PAINT_TRIS = 5_000_000


def encode_leaf(state: int) -> str:
    if not 0 <= state <= 17:
        raise ValueError(state)
    if state == 0:
        return ""
    if state < 3:
        return format(state << 2, "X")
    return format(state - 3, "X") + "C"


KEEP = 255  # leave the triangle as it is in the file
TREE = 254  # triangle has a subdivision tree (Orca code in "<layer>_tree")
MAX_TREE_TEXT = 64 * 1024 * 1024  # unpacked trees per layer at most
MAX_TREE_CODE = 1_000_000  # characters per triangle at most
_HEXCODE = re.compile(r"[0-9A-F]+")


def tree_states(code: str, top: int) -> set[int]:
    """Check an Orca subdivision tree (hex, reversed order); returns the states of the leaves."""
    if not code or len(code) > MAX_TREE_CODE or not _HEXCODE.fullmatch(code):
        raise EditError("paint_invalid")
    nib = [int(c, 16) for c in reversed(code)]
    pos = 0
    states: set[int] = set()
    # without recursion: stack of open nodes (depth)
    stack = [0]
    while stack:
        depth = stack.pop()
        if depth > 24 or pos >= len(nib):
            raise EditError("paint_invalid")
        n = nib[pos]
        pos += 1
        sides = n & 3
        if sides:
            if sides != 3 and n >> 2 == 3:
                raise EditError("paint_invalid")
            stack.extend([depth + 1] * (sides + 1))
            continue
        st = n >> 2
        if st == 3:
            if pos >= len(nib):
                raise EditError("paint_invalid")
            x = nib[pos]
            pos += 1
            if x == 15:
                raise EditError("paint_invalid")  # we have no states above 17
            st = x + 3
        if st > top:
            raise EditError("paint_invalid")
        states.add(st)
    if pos != len(nib):
        raise EditError("paint_invalid")
    return states


def _unpack(v, limit: int) -> bytes:
    try:
        # unpack at most limit + 1 bytes (protection against gzip bombs)
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        return d.decompress(base64.b64decode(v, validate=True), limit + 1)
    except (ValueError, TypeError, zlib.error):
        raise EditError("paint_invalid") from None


_PAINT_KEY = re.compile(r"[A-Za-z0-9_./ -]{1,200}\.model#\d{1,9}")
LEGACY_ATTR = {
    "color": "slic3rpe:mmu_segmentation",
    "supports": "slic3rpe:custom_supports",
    "seam": "slic3rpe:custom_seam",
}


def clean_paint(paint) -> dict[str, dict] | None:
    """Painting from the web app: [{key, n, color?, supports?, seam?, color_tree?, …}] with gzip+Base64.
    key: "mesh" (STL/OBJ) or "path#object-id" of a mesh in the 3MF. Per layer one byte per triangle:
    state, 255 = unchanged, 254 = tree; "<layer>_tree" are lines "triangle Orca-code" for the trees.
    Result {key: {"n": n, layer: bytes, "<layer>_tree": {triangle: code}}}; the length is checked by
    write_mesh_3mf / paint_project against the file."""
    if not paint:
        return None
    if not isinstance(paint, list) or len(paint) > MAX_ITEMS:
        raise EditError("paint_invalid")
    out: dict[str, dict] = {}
    total = 0
    for p in paint:
        if not isinstance(p, dict):
            raise EditError("paint_invalid")
        key, n = p.get("key"), p.get("n")
        if not isinstance(key, str) or key in out or not (key == "mesh" or _PAINT_KEY.fullmatch(key)) or ".." in key:
            raise EditError("paint_invalid")
        if not isinstance(n, int) or isinstance(n, bool) or not 0 < n <= MAX_PAINT_TRIS:
            raise EditError("paint_invalid")
        total += n
        if total > MAX_PAINT_TRIS:
            raise EditError("paint_invalid")
        layers: dict = {}
        for layer, top in PAINT_MAX.items():
            v = p.get(layer)
            if v is None:
                if p.get(f"{layer}_tree") is not None:
                    raise EditError("paint_invalid")
                continue
            raw = _unpack(v, n)
            if len(raw) != n or any(b > top and b not in (KEEP, TREE) for b in set(raw)):
                raise EditError("paint_invalid")
            trees: dict[int, str] = {}
            tv = p.get(f"{layer}_tree")
            if tv is not None:
                text = _unpack(tv, MAX_TREE_TEXT)
                if len(text) > MAX_TREE_TEXT:
                    raise EditError("paint_invalid")
                try:
                    lines = text.decode("ascii").split()
                except UnicodeDecodeError:
                    raise EditError("paint_invalid") from None
                if len(lines) % 2:
                    raise EditError("paint_invalid")
                for i in range(0, len(lines), 2):
                    if not lines[i].isdigit():
                        raise EditError("paint_invalid")
                    t = int(lines[i])
                    if t >= n or raw[t] != TREE or t in trees:
                        raise EditError("paint_invalid")
                    tree_states(lines[i + 1], top)
                    trees[t] = lines[i + 1]
            if raw.count(TREE) != len(trees):
                raise EditError("paint_invalid")
            if raw.count(KEEP) != n:
                layers[layer] = raw
                if trees:
                    layers[f"{layer}_tree"] = trees
        if layers:
            out[key] = {"n": n, **layers}
    return out or None


def paint_layers(paint: dict | None) -> list[str]:
    return sorted({layer for p in (paint or {}).values() for layer in p if layer in PAINT_MAX})


def _layer_states(p: dict, layer: str) -> set[int]:
    states = {b for b in set(p.get(layer, b"")) if b not in (KEEP, TREE)}
    for code in p.get(f"{layer}_tree", {}).values():
        states |= tree_states(code, PAINT_MAX[layer])
    return states


def paint_colors(paint: dict | None) -> int:
    """Highest painted filament number (at least 1)."""
    return max([1] + [s for p in (paint or {}).values() for s in _layer_states(p, "color")])


def paint_enforces_supports(paint: dict | None) -> bool:
    return any(1 in _layer_states(p, "supports") for p in (paint or {}).values())


def _code(layer_trees: dict, i: int, v: int) -> str:
    return layer_trees[i] if v == TREE else encode_leaf(v)


_TRI = re.compile(r"<triangle\b([^>]*?)(/?)>")


def _paint_object(xml: str, oid: str, n: int, layers: list[tuple[str, bytes, dict]]) -> str:
    """Write painting into an object's triangles (255 = keep the attribute, 0 = remove)."""
    m = re.search(rf'<object\b[^>]*\bid="{re.escape(oid)}"[^>]*>', xml)
    if not m:
        raise EditError("paint_mismatch")
    end = xml.find("</object>", m.end())
    if end < 0:
        raise EditError("paint_mismatch")
    body = xml[m.end() : end]
    if len(_TRI.findall(body)) != n:
        raise EditError("paint_mismatch")
    k = -1

    def tri(t: re.Match) -> str:
        nonlocal k
        k += 1
        attrs = t.group(1)
        for layer, arr, trees in layers:
            v = arr[k]
            if v == KEEP:
                continue
            for name in (PAINT_ATTR[layer], LEGACY_ATTR[layer]):
                attrs = re.sub(rf'\s{re.escape(name)}="[^"]*"', "", attrs)
            if v:
                attrs += f' {PAINT_ATTR[layer]}="{_code(trees, k, v)}"'
        return f"<triangle{attrs}{t.group(2)}>"

    return xml[: m.end()] + _TRI.sub(tri, body) + xml[end:]


def paint_project(src: Path, dst: Path, paint: dict) -> None:
    """Write a 3MF project with changed painting (keys "path#object-id" from clean_paint)."""
    by_file: dict[str, list[tuple[str, dict]]] = {}
    for key, p in paint.items():
        path, _, oid = key.rpartition("#")
        if key == "mesh" or not path:
            raise EditError("paint_mismatch")
        by_file.setdefault(path.lstrip("/"), []).append((oid, p))
    with zipfile.ZipFile(src) as zin:
        names = set(zin.namelist())
        if any(f not in names for f in by_file):
            raise EditError("paint_mismatch")
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                data = zin.read(info.filename)
                if info.filename in by_file:
                    xml = data.decode("utf-8")
                    for oid, p in by_file[info.filename]:
                        layers = [(layer, p[layer], p.get(f"{layer}_tree", {})) for layer in PAINT_MAX if layer in p]
                        xml = _paint_object(xml, oid, p["n"], layers)
                    data = xml.encode("utf-8")
                zout.writestr(info, data)


def _fmt(m: list[float]) -> str:
    out = []
    for v in m:
        t = f"{v:.6f}".rstrip("0").rstrip(".")
        out.append("0" if t in ("", "-0") else t)
    return " ".join(out)


# --- 3MF-Projekte ----------------------------------------------------------------------------------


def _transform(item: str) -> list[float]:
    t = re.search(r'\btransform="([^"]*)"', item)
    if not t:
        return [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]
    vals = [float(v) for v in t.group(1).split()]
    return vals if len(vals) == 12 else [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]


def _attr(item: str, name: str) -> str | None:
    m = re.search(rf'\b{name}="([^"]*)"', item)
    return m.group(1) if m else None


def project_items(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        text = z.read(_MODEL).decode("utf-8")
    build = _BUILD.search(text)
    return _ITEM.findall(build.group(2)) if build else []


def plate_scene(path: Path, plate: int) -> dict:
    """Objects of the plate with their placement relative to the plate (for the web app)."""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        text = z.read(_MODEL).decode("utf-8")
        cfg = files3d._cfg(z) or {}
        settings = z.read(files3d.MODEL_CFG) if files3d.MODEL_CFG in names else None
    build = _BUILD.search(text)
    items = _ITEM.findall(build.group(2)) if build else []
    bed = _bed(cfg)
    plates: list[list[str]] = []
    obj_names: dict[str, str] = {}
    if settings:
        try:
            root = ET.fromstring(settings)
            for o in root.findall("object"):
                obj_names[o.get("id")] = next(
                    (m.get("value") for m in o.findall("metadata") if m.get("key") == "name"), ""
                )
            for p in root.findall("plate"):
                plates.append(
                    [
                        i.find("metadata[@key='object_id']").get("value")
                        for i in p.findall("model_instance")
                        if i.find("metadata[@key='object_id']") is not None
                    ]
                )
        except ET.ParseError:
            plates = []
    n = max(len(plates), 1)
    idx = min(max(plate, 1), n) - 1
    cols = _cols(n)
    origin = [(idx % cols) * 1.2 * bed[0], -(idx // cols) * 1.2 * bed[1]]
    listed = {o for p in plates for o in p}
    out = []
    for i, it in enumerate(items):
        oid = _attr(it, "objectid")
        on_plate = (oid in plates[idx]) if plates and listed else idx == 0
        if not on_plate or _attr(it, "printable") == "0":
            continue
        m = _transform(it)
        out.append(
            {
                "index": i,
                "object_id": oid,
                "name": obj_names.get(oid, ""),
                "m": m[:9] + [m[9] - origin[0], m[10] - origin[1], m[11]],
            }
        )
    return {
        "bed": bed,
        "bed_known": bool(cfg.get("printable_area")),
        "origin": origin,
        "plates": n,
        "items": out,
        "item_count": len(items),
    }


def project_bed(path: Path) -> list[float] | None:
    """Bed size the project was made for (printable_area), otherwise None."""
    try:
        with zipfile.ZipFile(path) as z:
            cfg = files3d._cfg(z) or {}
    except (OSError, zipfile.BadZipFile):
        return None
    return _bed(cfg) if cfg.get("printable_area") else None


def bed_size(cfg: dict) -> list[float]:
    """Bed size (width, depth in mm) from printable_area of a project or printer profile."""
    return _bed(cfg)


def shift_edit(edit: list[dict], dx: float, dy: float) -> list[dict]:
    """Shift the placements of an edit (only the translation of the matrix)."""
    return [{**e, "m": [*e["m"][:9], e["m"][9] + dx, e["m"][10] + dy, *e["m"][11:]]} for e in edit]


def _cols(n: int) -> int:
    v = math.sqrt(n)
    r = round(v)
    return r + 1 if v > r else r


def _bed(cfg: dict) -> list[float]:
    area = cfg.get("printable_area") or []
    try:
        pts = [[float(c) for c in p.split("x")] for p in area]
        return [max(p[0] for p in pts) - min(p[0] for p in pts), max(p[1] for p in pts) - min(p[1] for p in pts)]
    except (ValueError, IndexError, AttributeError):
        return [256.0, 256.0]


def edit_project(src: Path, dst: Path, edit: list[dict]) -> None:
    """Write a 3MF project with the edited items as a one-plate project."""
    with zipfile.ZipFile(src) as zin:
        text = zin.read(_MODEL).decode("utf-8")
        build = _BUILD.search(text)
        items = _ITEM.findall(build.group(2)) if build else []
        if not items:
            raise EditError("edit_invalid")
        new = []
        seen: dict[int, int] = {}
        for k, e in enumerate(edit):
            it = items[e["src"]]
            it = re.sub(r'\s+transform="[^"]*"', "", it)
            it = re.sub(r"(<item\b)", rf'\1 transform="{_fmt(e["m"])}"', it, count=1)
            it = re.sub(r'\bprintable="[^"]*"', 'printable="1"', it)
            seen[e["src"]] = seen.get(e["src"], 0) + 1
            if seen[e["src"]] > 1:  # copy: own UUID
                it = re.sub(r'(p:UUID=")[^"]*(")', rf"\g<1>{0xC0000000 + k:08x}-c0de-4000-8000-{k:012x}\2", it)
            new.append(it)
        text = text[: build.start(2)] + "\n  " + "\n  ".join(new) + "\n " + text[build.end(2) :]
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                if info.filename == _MODEL:
                    data = text.encode("utf-8")
                elif info.filename == files3d.MODEL_CFG:
                    data = _one_plate(zin.read(info.filename).decode("utf-8")).encode("utf-8")
                else:
                    data = zin.read(info.filename)
                zout.writestr(info, data)


def scale_project(src: Path, dst: Path, sx: float, sz: float) -> None:
    """Shrinkage compensation: every build item scaled in world x and y by sx and in z by sz, around its own position
    in x/y and from the bed up in z (3MF transforms are row vectors: the columns are world x, y, z)."""
    with zipfile.ZipFile(src) as zin:
        text = zin.read(_MODEL).decode("utf-8")
        build = _BUILD.search(text)
        if not build:
            raise EditError("edit_invalid")

        def one(m: re.Match) -> str:
            it = m.group(0)
            t = _transform(it)
            for i in (0, 1, 3, 4, 6, 7):
                t[i] *= sx
            for i in (2, 5, 8):
                t[i] *= sz
            t[11] *= sz
            it = re.sub(r'\s+transform="[^"]*"', "", it)
            return re.sub(r"(<item\b)", rf'\1 transform="{_fmt(t)}"', it, count=1)

        items = _ITEM.sub(one, build.group(2))
        text = text[: build.start(2)] + items + text[build.end(2) :]
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                zout.writestr(info, text.encode("utf-8") if info.filename == _MODEL else zin.read(info.filename))


def _one_plate(xml: str) -> str:
    """Only one plate without fixed object assignment (then everything is on plate 1), without assembly view."""
    plates = list(re.finditer(r"<plate>.*?</plate>", xml, re.S))
    if plates:
        first = re.sub(r"\s*<model_instance>.*?</model_instance>", "", plates[0].group(0), flags=re.S)
        first = re.sub(r'(key="plater_id" value=")[^"]*"', r'\g<1>1"', first)
        parts, last = [], 0
        for i, p in enumerate(plates):
            parts.append(xml[last : p.start()])
            if i == 0:
                parts.append(first)
            last = p.end()
        parts.append(xml[last:])
        xml = "".join(parts)
    return re.sub(r"<assemble>.*?</assemble>", "<assemble>\n  </assemble>", xml, flags=re.S)


# --- STL / OBJ -------------------------------------------------------------------------------------


def read_mesh(path: Path) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    verts, tris, _, _ = read_mesh_raw(path)
    return verts, tris


def read_mesh_raw(path: Path):
    """Like read_mesh, plus per triangle its number in the file and the count of all triangles in the file
    (degenerate ones included). The web app (Three.js loader) counts the same way; the painting refers to that."""
    ext = path.suffix.lower()
    if ext == ".obj":
        return _read_obj(path)
    data = path.read_bytes()
    if len(data) >= 84:
        n = struct.unpack_from("<I", data, 80)[0]
        if n > 0 and len(data) == 84 + 50 * n:
            return _read_stl_binary(data, n)
    return _read_stl_ascii(data.decode("utf-8", errors="ignore"))


def _read_stl_binary(data: bytes, n: int):
    index: dict[bytes, int] = {}
    keys: list[bytes] = []
    tris = []
    raw = []
    for i in range(n):
        o = 84 + 50 * i + 12
        t = []
        for k in range(3):
            key = data[o + 12 * k : o + 12 * k + 12]
            v = index.get(key)
            if v is None:
                v = index[key] = len(keys)
                keys.append(key)
            t.append(v)
        if t[0] != t[1] and t[1] != t[2] and t[0] != t[2]:
            tris.append(tuple(t))
            raw.append(i)
    flat = struct.unpack(f"<{3 * len(keys)}f", b"".join(keys))
    verts = [(flat[3 * i], flat[3 * i + 1], flat[3 * i + 2]) for i in range(len(keys))]
    return verts, tris, raw, n


def _read_stl_ascii(text: str):
    index: dict[tuple, int] = {}
    verts, tris, cur, raw = [], [], [], []
    count = 0
    for line in text.splitlines():
        p = line.split()
        if p and p[0] == "vertex" and len(p) >= 4:
            v = (float(p[1]), float(p[2]), float(p[3]))
            i = index.get(v)
            if i is None:
                i = index[v] = len(verts)
                verts.append(v)
            cur.append(i)
            if len(cur) == 3:
                if len(set(cur)) == 3:
                    tris.append(tuple(cur))
                    raw.append(count)
                count += 1
                cur = []
    return verts, tris, raw, count


def _read_obj(path: Path):
    verts, tris, raw = [], [], []
    count = 0
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                ids = []
                for tok in line.split()[1:]:
                    i = int(tok.split("/")[0])
                    ids.append(i - 1 if i > 0 else len(verts) + i)
                for k in range(1, len(ids) - 1):
                    t = (ids[0], ids[k], ids[k + 1])
                    if len(set(t)) == 3:
                        tris.append(t)
                        raw.append(count)
                    count += 1
    return verts, tris, raw, count


def write_mesh_3mf(
    src: Path,
    dst: Path,
    edit: list[dict],
    name: str = "Modell",
    paint: dict | None = None,
    parts: dict | None = None,
    extruder: int = 1,
) -> None:
    """STL/OBJ as a 3MF with one object and one build item per copy.
    paint: {layer: bytes per triangle of the file} (clean_paint "mesh"), written as paint_color/paint_supports/paint_seam."""
    verts, tris, raw, count = read_mesh_raw(src)
    if not tris:
        raise EditError("edit_empty_mesh")
    layers = []
    for layer in PAINT_MAX:
        arr = (paint or {}).get(layer)
        if arr is None:
            continue
        if len(arr) != count:
            raise EditError("paint_mismatch")
        layers.append((PAINT_ATTR[layer], arr, paint.get(f"{layer}_tree", {})))
    vx = "".join(f'<vertex x="{x:.5g}" y="{y:.5g}" z="{z:.5g}"/>' for x, y, z in verts)

    def tri(k: int, t: tuple[int, int, int]) -> str:
        extra = ""
        for attr, arr, trees in layers:
            v = arr[raw[k]]
            if v and v != KEEP:
                extra += f' {attr}="{_code(trees, raw[k], v)}"'
        return f'<triangle v1="{t[0]}" v2="{t[1]}" v3="{t[2]}"{extra}/>'

    tx = "".join(tri(k, t) for k, t in enumerate(tris))
    safe = re.sub(r'[<>&"]', "", name)[:80] or "Modell"
    resources = (
        f'<object id="1" name="{safe}" type="model"><mesh><vertices>{vx}</vertices>'
        f"<triangles>{tx}</triangles></mesh></object>"
    )
    spec = (parts or {}).get(0)
    obj_id = 1
    settings_xml = ranges_xml = None
    if spec:
        # object made of components: the file's mesh plus parts (all in object coordinates)
        plist = spec["parts"]
        resources += "".join(_mesh_xml(2 + k, pt["tri"]) for k, pt in enumerate(plist))
        obj_id = 2 + len(plist)
        comps = "".join(
            f'<component objectid="{1 + k}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>' for k in range(len(plist) + 1)
        )
        resources += f'<object id="{obj_id}" name="{safe}" type="model"><components>{comps}</components></object>'
        settings_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n'
            f'  <object id="{obj_id}">\n    <metadata key="name" value="{safe}"/>\n'
            f'    <metadata key="extruder" value="{extruder}"/>\n'
            + _part_xml(1, "normal_part", safe, {})
            + "".join(_part_xml(2 + k, SUBTYPE[pt["kind"]], pt["name"], pt["settings"]) for k, pt in enumerate(plist))
            + '  </object>\n  <plate>\n    <metadata key="plater_id" value="1"/>\n  </plate>\n'
            "  <assemble>\n  </assemble>\n</config>\n"
        )
        if spec["ranges"]:
            ranges_xml = _ranges_xml({1: spec["ranges"]})
    elif extruder != 1:
        settings_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n'
            f'  <object id="1">\n    <metadata key="name" value="{safe}"/>\n'
            f'    <metadata key="extruder" value="{extruder}"/>\n'
            + _part_xml(1, "normal_part", safe, {})
            + '  </object>\n  <plate>\n    <metadata key="plater_id" value="1"/>\n  </plate>\n'
            "  <assemble>\n  </assemble>\n</config>\n"
        )
    items = "".join(f'<item objectid="{obj_id}" transform="{_fmt(e["m"])}"/>' for e in edit)
    model = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
        f"<resources>{resources}</resources><build>{items}</build></model>"
    )
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
            "</Types>",
        )
        z.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
        )
        z.writestr(_MODEL, model)
        if settings_xml:
            z.writestr(files3d.MODEL_CFG, settings_xml)
        if ranges_xml:
            z.writestr(RANGES_CFG, ranges_xml)


# --- Parts (M7): modifiers, negative parts, text, height ranges ----------------------------------
# Input from the web app: {"<src>": {"parts": [...], "ranges": [...], "adaptive": {"quality"}}} per source (applies
# to all copies); "adaptive" = adaptive layer height, written at slice time (engine/adaptive.py).
# Part: {"kind": "modifier"|"negative"|"part", "name", "mesh": base64 Float32 (9 numbers per triangle, object coordinates),
#        "settings": {…}}. Height range: {"min_z", "max_z" (mm above the bottom), "settings": {…}}.
# Orca takes this from Metadata/model_settings.config (<part subtype=…>) and Metadata/layer_config_ranges.xml
# (object number = order of the first build item per object, 1-based); checked with the Orca CLI.

RANGES_CFG = "Metadata/layer_config_ranges.xml"
SUBTYPE = {"modifier": "modifier_part", "negative": "negative_part", "part": "normal_part"}
MAX_PARTS = 20
MAX_RANGES = 20
MAX_PART_FLOATS = 900_000  # 100 000 triangles per part


def _pct(v, lo=0, hi=100):
    n = float(v)
    if not lo <= n <= hi:
        raise ValueError
    return f"{round(n, 1):g}%"


def _int_in(lo, hi):
    def f(v):
        n = int(v)
        if isinstance(v, bool) or not lo <= n <= hi:
            raise ValueError
        return str(n)

    return f


def _float_in(lo, hi):
    def f(v):
        n = float(v)
        if not lo <= n <= hi:
            raise ValueError
        return f"{round(n, 3):g}"

    return f


def _extruder(v):
    """Filament number 1–16 or mix "m1"–"m8" (resolve_mixes converts them later)."""
    if isinstance(v, str) and re.fullmatch(r"m[1-8]", v):
        return v
    return _int_in(1, 16)(v)


PART_SETTINGS = {
    "sparse_infill_density": _pct,
    "wall_loops": _int_in(0, 20),
    "top_shell_layers": _int_in(0, 50),
    "bottom_shell_layers": _int_in(0, 50),
    "extruder": _extruder,
}
RANGE_SETTINGS = {
    "layer_height": _float_in(0.04, 0.6),
    "sparse_infill_density": _pct,
    "wall_loops": _int_in(0, 20),
    "extruder": _extruder,
}


def _settings(raw, allowed: dict) -> dict[str, str]:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or len(raw) > len(allowed):
        raise EditError("parts_invalid")
    out = {}
    for k, v in raw.items():
        if k not in allowed:
            raise EditError("parts_invalid")
        if v is None or v == "":
            continue
        try:
            out[k] = allowed[k](v)
        except (TypeError, ValueError):
            raise EditError("parts_invalid") from None
    return out


def clean_parts(raw, n_sources: int) -> dict[int, dict] | None:
    """Checks parts and height ranges from the web app; None = none."""
    if not raw:
        return None
    if not isinstance(raw, dict) or len(raw) > n_sources:
        raise EditError("parts_invalid")
    out: dict[int, dict] = {}
    total = 0
    for key, val in raw.items():
        try:
            src = int(key)
        except (TypeError, ValueError):
            raise EditError("parts_invalid") from None
        if not 0 <= src < n_sources or not isinstance(val, dict):
            raise EditError("parts_invalid")
        parts, ranges = val.get("parts") or [], val.get("ranges") or []
        if not isinstance(parts, list) or not isinstance(ranges, list):
            raise EditError("parts_invalid")
        if len(parts) > MAX_PARTS or len(ranges) > MAX_RANGES:
            raise EditError("parts_too_many")
        cp = []
        for p in parts:
            if not isinstance(p, dict) or p.get("kind") not in SUBTYPE or not isinstance(p.get("mesh"), str):
                raise EditError("parts_invalid")
            data = _unpack(p["mesh"], MAX_PART_FLOATS * 4)
            if not data or len(data) % 36 or len(data) > MAX_PART_FLOATS * 4:
                raise EditError("parts_invalid")
            tri = struct.unpack(f"<{len(data) // 4}f", data)
            if not all(math.isfinite(v) and abs(v) < 10000 for v in tri):
                raise EditError("parts_invalid")
            total += len(tri)
            allowed = (
                PART_SETTINGS
                if p["kind"] == "modifier"
                else ({"extruder": PART_SETTINGS["extruder"]} if p["kind"] == "part" else {})
            )
            name = re.sub(r'[<>&"]', "", str(p.get("name") or ""))[:60] or p["kind"]
            cp.append({"kind": p["kind"], "name": name, "tri": tri, "settings": _settings(p.get("settings"), allowed)})
        # Orca (Bambu projects) only assigns the parts correctly in this order: negative, modifier, part.
        # Otherwise parts on top of the object or modifiers silently drop out.
        cp.sort(key=lambda x: ("negative", "modifier", "part").index(x["kind"]))
        cr = []
        for r in ranges:
            if not isinstance(r, dict):
                raise EditError("parts_invalid")
            try:
                lo, hi = float(r.get("min_z")), float(r.get("max_z"))
            except (TypeError, ValueError):
                raise EditError("parts_invalid") from None
            if not (math.isfinite(lo) and math.isfinite(hi) and 0 <= lo < hi <= 2000):
                raise EditError("parts_invalid")
            st = _settings(r.get("settings"), RANGE_SETTINGS)
            if st:
                cr.append({"min_z": lo, "max_z": hi, "settings": st})
        try:
            ad = adaptive.clean(val.get("adaptive"))  # adaptive layer height (engine/adaptive.py)
        except (TypeError, ValueError):
            raise EditError("parts_invalid") from None
        if cp or cr or ad:
            out[src] = {"parts": cp, "ranges": cr, "adaptive": ad}
    if total > MAX_PART_FLOATS * 3:
        raise EditError("parts_too_big")
    return out or None


def _mesh_xml(oid: int, tri, extra: str = "") -> str:
    """Mesh object from flat triangles (vertices are merged)."""
    idx: dict[tuple, int] = {}
    vs: list[str] = []
    ts: list[str] = []
    for i in range(0, len(tri), 9):
        ids = []
        for o in (0, 3, 6):
            k = (round(tri[i + o], 5), round(tri[i + o + 1], 5), round(tri[i + o + 2], 5))
            j = idx.get(k)
            if j is None:
                j = idx[k] = len(vs)
                vs.append(f'<vertex x="{k[0]:g}" y="{k[1]:g}" z="{k[2]:g}"/>')
            ids.append(j)
        if len(set(ids)) == 3:
            ts.append(f'<triangle v1="{ids[0]}" v2="{ids[1]}" v3="{ids[2]}"/>')
    return (
        f'<object id="{oid}"{extra} type="model"><mesh><vertices>{"".join(vs)}</vertices>'
        f"<triangles>{''.join(ts)}</triangles></mesh></object>"
    )


def _part_xml(pid: int, subtype: str, name: str, settings: dict) -> str:
    meta = "".join(f'<metadata key="{k}" value="{v}"/>' for k, v in settings.items())
    return (
        f'    <part id="{pid}" subtype="{subtype}">\n      <metadata key="name" value="{name}"/>\n'
        f'      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n      {meta}\n    </part>\n'
    )


def _ranges_xml(by_index: dict[int, list[dict]]) -> str:
    out = ['<?xml version="1.0" encoding="utf-8"?>\n<objects>']
    for idx, ranges in sorted(by_index.items()):
        out.append(f' <object id="{idx}">')
        for r in sorted(ranges, key=lambda r: r["min_z"]):
            opts = "".join(f'<option opt_key="{k}">{v}</option>' for k, v in r["settings"].items())
            if "layer_height" not in r["settings"]:  # without a layer height Orca crashes (e.g. extruder only)
                opts = '<option opt_key="layer_height">0.2</option>' + opts
            if "extruder" not in r["settings"]:
                opts = '<option opt_key="extruder">0</option>' + opts
            out.append(f'  <range min_z="{r["min_z"]:g}" max_z="{r["max_z"]:g}">{opts}</range>')
        out.append(" </object>")
    out.append("</objects>\n")
    return "\n".join(out)


def parts_extruders(parts: dict | None) -> int:
    """Highest filament number in parts and height ranges (0 = none)."""
    n = 0
    for spec in (parts or {}).values():
        for x in spec["parts"] + spec["ranges"]:
            v = str(x["settings"].get("extruder", "0") or "0")
            if v.isdigit():
                n = max(n, int(v))
    return n


def resolve_mixes(parts: dict | None, n_phys: int, n_mix: int) -> None:
    """Turn mixes ("m1" …) in parts and height ranges into filament numbers: Orca counts mixed
    filaments after the real ones (with 2 filaments the first mix is filament 3)."""
    for spec in (parts or {}).values():
        for x in spec["parts"] + spec["ranges"]:
            v = x["settings"].get("extruder")
            if isinstance(v, str) and v.startswith("m"):
                k = int(v[1:])
                if k > n_mix:
                    raise EditError("mix_unknown")
                x["settings"]["extruder"] = str(n_phys + k)


def clean_mixes(raw, n_phys: int) -> str:
    """Mixes from the web app [{a, b, ratio}] as Snapmaker Orca's mixed_filament_definitions:
    lines "a,b,an,own,share of B in %", separated by ";" (checked with Snapmaker Orca 2.4.1)."""
    if not raw:
        return ""
    if not isinstance(raw, list) or len(raw) > 8:
        raise EditError("mix_invalid")
    rows = []
    for m in raw:
        try:
            a, b, r = int(m["a"]), int(m["b"]), int(m["ratio"])
        except (KeyError, TypeError, ValueError):
            raise EditError("mix_invalid") from None
        if not (1 <= a <= n_phys and 1 <= b <= n_phys and a != b and 5 <= r <= 95):
            raise EditError("mix_invalid")
        rows.append(f"{a},{b},1,1,{r}")
    return ";".join(rows)


def set_object_extruder(src: Path, dst: Path, extruder: int) -> None:
    """3MF project: set all objects (and their normal parts) to one filament. Painting stays."""
    with zipfile.ZipFile(src) as zin:
        cfg = zin.read(files3d.MODEL_CFG).decode("utf-8") if files3d.MODEL_CFG in zin.namelist() else None

        def obj(m: re.Match) -> str:
            block = m.group(0)
            head_end = block.find("<part")
            head, rest = (block, "") if head_end < 0 else (block[:head_end], block[head_end:])
            if 'key="extruder"' in head:
                head = re.sub(r'(<metadata key="extruder" value=")\d+(")', rf"\g<1>{extruder}\2", head)
            else:
                head = re.sub(
                    r"(<object id=\"[^\"]*\">)", rf'\1<metadata key="extruder" value="{extruder}"/>', head, count=1
                )

            def part(pm: re.Match) -> str:
                p = pm.group(0)
                if 'subtype="normal_part"' in p:
                    p = re.sub(r'(<metadata key="extruder" value=")\d+(")', rf"\g<1>{extruder}\2", p)
                return p

            return head + re.sub(r"<part\b.*?</part>", part, rest, flags=re.S)

        new_cfg = cfg is None
        if new_cfg:
            # simple 3MF without settings: create one entry with its parts per object in the build
            text = zin.read(_MODEL).decode("utf-8")
            objs = {m.group(1): m.group(0) for m in _OBJ.finditer(text)}
            blocks = []
            for it in project_items(src):
                oid = _attr(it, "objectid")
                if not oid or oid not in objs or any(f'<object id="{oid}">' in b for b in blocks):
                    continue
                n = max(1, objs[oid].count("<component "))
                blocks.append(
                    f'  <object id="{oid}">\n    <metadata key="extruder" value="{extruder}"/>\n'
                    + "".join(_part_xml(k + 1, "normal_part", f"Teil {k + 1}", {}) for k in range(n))
                    + "  </object>\n"
                )
            cfg = (
                '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n'
                + "".join(blocks)
                + '  <plate>\n    <metadata key="plater_id" value="1"/>\n  </plate>\n  <assemble>\n  </assemble>\n</config>\n'
            )
        else:
            cfg = re.sub(r'<object id="[^"]*">.*?</object>', obj, cfg, flags=re.S)
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                data = cfg.encode("utf-8") if info.filename == files3d.MODEL_CFG else zin.read(info.filename)
                zout.writestr(info, data)
            if new_cfg:
                zout.writestr(files3d.MODEL_CFG, cfg)


def source_objects(path: Path) -> list[str]:
    """Object id per build item of the original file (source → object)."""
    return [_attr(it, "objectid") or "" for it in project_items(path)]


_OBJ = re.compile(r'<object\b[^>]*?\bid="([^"]+)"[^>]*?(?:/>|(?<!/)>.*?</object>)', re.S)
PARTS_FILE = "3D/Objects/plateful_parts.model"
_P_NS = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"


def parts_project(src: Path, dst: Path, parts: dict[int, dict], objects: list[str]) -> None:
    """Write parts and height ranges into a 3MF project. objects: object id per source (source_objects)."""
    by_obj: dict[str, dict] = {}
    for s, spec in parts.items():
        if s < len(objects) and objects[s]:
            by_obj.setdefault(objects[s], spec)
    with zipfile.ZipFile(src) as zin:
        names = set(zin.namelist())
        text = zin.read(_MODEL).decode("utf-8")
        cfg = zin.read(files3d.MODEL_CFG).decode("utf-8") if files3d.MODEL_CFG in names else None
        rels_name = "3D/_rels/3dmodel.model.rels"
        rels = zin.read(rels_name).decode("utf-8") if rels_name in names else None
        objs = {m.group(1): m for m in _OBJ.finditer(text)}
        next_id = max([int(i) for i in objs if i.isdigit()] + [0]) + 1
        side: list[str] = []  # meshes for the separate file (Bambu projects, components with p:path)
        inline: list[str] = []  # meshes in the main model (simple 3MF)
        replace: dict[str, str] = {}
        cfg_objects: dict[str, str] = {}
        for oid, spec in by_obj.items():
            m = objs.get(oid)
            if not m:
                continue
            obj = m.group(0)
            plist = spec["parts"]
            if not plist and not spec["ranges"]:
                continue  # only adaptive layer height: written later (engine/adaptive.py)
            if "<components>" in obj:
                uses_path = "p:path=" in obj
                comps = []
                for pt in plist:
                    pid = next_id
                    next_id += 1
                    if uses_path:
                        side.append(_mesh_xml(pid, pt["tri"]))
                        comps.append(
                            f'<component p:path="/{PARTS_FILE}" objectid="{pid}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>'
                        )
                    else:
                        inline.append(_mesh_xml(pid, pt["tri"]))
                        comps.append(f'<component objectid="{pid}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>')
                n_old = obj.count("<component ")
                obj = obj.replace("</components>", "".join(comps) + "</components>")
            else:
                # mesh directly in the object: the mesh becomes its own object, the object becomes a group of components
                mesh_id = next_id
                next_id += 1
                mesh = re.search(r"<mesh>.*</mesh>", obj, re.S).group(0)
                inline.append(f'<object id="{mesh_id}" type="model">{mesh}</object>')
                comps = [f'<component objectid="{mesh_id}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>']
                for pt in plist:
                    inline.append(_mesh_xml(next_id, pt["tri"]))
                    comps.append(f'<component objectid="{next_id}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>')
                    next_id += 1
                head = re.match(r"<object\b[^>]*>", obj).group(0)
                obj = f"{head}<components>{''.join(comps)}</components></object>"
                n_old = 1
            replace[oid] = obj
            cfg_objects[oid] = "".join(
                _part_xml(n_old + 1 + k, SUBTYPE[pt["kind"]], pt["name"], pt["settings"]) for k, pt in enumerate(plist)
            )
        for oid, obj in replace.items():
            text = text.replace(objs[oid].group(0), obj)
        if inline:
            text = text.replace("</resources>", "".join(inline) + "</resources>", 1)
        if side and "xmlns:p=" not in text[:2000]:
            text = re.sub(r"<model\b", f'<model xmlns:p="{_P_NS}"', text, count=1)
        # configuration: attach the parts to the object (or create the object)
        if cfg_objects:
            if cfg is None:
                cfg = '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n</config>\n'
            for oid, xml in cfg_objects.items():
                m = re.search(rf'<object id="{re.escape(oid)}">.*?</object>', cfg, re.S)
                if m:
                    cfg = cfg[: m.end() - len("</object>")] + xml + "  </object>" + cfg[m.end() :]
                else:
                    first = "" if "<components>" in objs[oid].group(0) else _part_xml(1, "normal_part", "Modell", {})
                    if "<components>" in objs[oid].group(0):
                        first = "".join(
                            _part_xml(k + 1, "normal_part", f"Teil {k + 1}", {})
                            for k in range(objs[oid].group(0).count("<component "))
                        )
                    block = (
                        f'  <object id="{oid}">\n    <metadata key="name" value="Modell"/>\n'
                        f'    <metadata key="extruder" value="1"/>\n{first}{xml}  </object>\n'
                    )
                    cfg = cfg.replace("</config>", block + "</config>", 1)
        # height ranges: object number = order of the first build item per object
        order: list[str] = []
        build = _BUILD.search(text)
        for it in _ITEM.findall(build.group(2)) if build else []:
            o = _attr(it, "objectid")
            if o not in order:
                order.append(o)
        ranges = {
            order.index(oid) + 1: spec["ranges"] for oid, spec in by_obj.items() if spec["ranges"] and oid in order
        }
        side_model = None
        if side:
            side_model = (
                '<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
                'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
                f"<resources>{''.join(side)}</resources><build/></model>"
            )
            rel = (
                f'<Relationship Target="/{PARTS_FILE}" Id="rel_plateful_parts" '
                'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
            )
            if rels is None:
                rels = (
                    '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships '
                    'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + rel + "</Relationships>"
                )
            elif PARTS_FILE not in rels:
                rels = rels.replace("</Relationships>", rel + "</Relationships>")
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            written = set()
            for info in zin.infolist():
                fn = info.filename
                if fn == _MODEL:
                    data = text.encode("utf-8")
                elif fn == files3d.MODEL_CFG and cfg is not None:
                    data = cfg.encode("utf-8")
                elif fn == rels_name and side_model:
                    data = rels.encode("utf-8")
                elif fn == RANGES_CFG and ranges:
                    continue
                else:
                    data = zin.read(fn)
                zout.writestr(info, data)
                written.add(fn)
            if cfg is not None and files3d.MODEL_CFG not in written:
                zout.writestr(files3d.MODEL_CFG, cfg)
            if side_model:
                zout.writestr(PARTS_FILE, side_model)
                if rels_name not in written:
                    zout.writestr(rels_name, rels)
            if ranges:
                zout.writestr(RANGES_CFG, _ranges_xml(ranges))
