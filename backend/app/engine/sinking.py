"""Objects sunk below the bed (Bambu Studio "sinking"): flatten the part below z = 0 onto the bed.

Orca's CLI (2.4.1 and 2.4.2) crashes on loading a project with such an object (PartPlate::check_outside asks the GUI for the
build volume). Bambu Studio and Orca only print the part above the bed anyway, so: split the triangles that cross
the bed plane and move everything below onto it. The mesh stays closed, the part above z = 0 stays exactly as it
was, the part below becomes a flat sheet at z = 0 that no layer cuts.
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from . import scene

ROOT = "3D/3dmodel.model"
EPS = 1e-4

_OBJ = re.compile(r'(<object\b[^>]*\bid="(\d+)"[^>]*>)(.*?)(</object>)', re.S)
_COMP = re.compile(r"<component\b[^>]*?/>", re.S)
_ITEM = re.compile(r"<item\b[^>]*?/>", re.S)
_VERT = re.compile(r"<vertex\b[^>]*?/>")
_TRI = re.compile(r"<triangle\b[^>]*?/>")
_PAINT = re.compile(r'\s(paint_color|paint_supports|paint_seam|slope_paint|fuzzy_skin)="([^"]*)"')


def _split_attrs(tag: str) -> str:
    """Attributes for the pieces of a split triangle: its paint only if it's one colour (a subdivision tree
    doesn't fit the smaller triangles), everything else as it was."""
    rest = re.sub(r'\s(v1|v2|v3)="[^"]*"', "", tag)[len("<triangle") : -2]

    def keep(m: re.Match) -> str:
        try:
            states = scene.tree_states(m[2], 17)
        except scene.EditError:
            return ""
        return f' {m[1]}="{scene.encode_leaf(states.pop())}"' if len(states) == 1 and 0 not in states else ""

    return _PAINT.sub(keep, rest)


def _attr(tag: str, name: str) -> str | None:
    m = re.search(rf'(?:^|\s){re.escape(name)}="([^"]*)"', tag)
    return m[1] if m else None


def _mat(s: str | None) -> list[float]:
    v = [float(x) for x in s.split()] if s else []
    return v if len(v) == 12 else [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]


def _mul(a: list[float], b: list[float]) -> list[float]:
    """a then b (row vectors: p·a·b)."""
    r = [0.0] * 12
    for i in range(3):
        for j in range(3):
            r[i * 3 + j] = sum(a[i * 3 + k] * b[k * 3 + j] for k in range(3))
    for j in range(3):
        r[9 + j] = sum(a[9 + k] * b[k * 3 + j] for k in range(3)) + b[9 + j]
    return r


def _z(m: list[float], p) -> float:
    return p[0] * m[2] + p[1] * m[5] + p[2] * m[8] + m[11]


def _down(m: list[float]) -> tuple[float, float, float] | None:
    """Local direction that changes world z by 1 and x, y by 0 (third row of the inverse)."""
    a, b, c, d, e, f, g, h, i = m[:9]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-12:
        return None
    # inverse column for world z: solve v·M3 = (0, 0, 1)
    return ((d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det)


def flatten_mesh(mesh: str, m: list[float]) -> str | None:
    """Mesh XML (<mesh>…</mesh>) with world transform m → new mesh XML, or None if nothing is below the bed."""
    verts = [[float(_attr(v, "x")), float(_attr(v, "y")), float(_attr(v, "z"))] for v in _VERT.findall(mesh)]
    zs = [_z(m, p) for p in verts]
    if not verts or min(zs) >= -EPS:
        return None
    dz = _down(m)
    if dz is None:
        return None
    tris = _TRI.findall(mesh)
    cut: dict[tuple[int, int], int] = {}

    def on_plane(i: int, j: int) -> int:
        k = (min(i, j), max(i, j))
        if k not in cut:
            t = zs[i] / (zs[i] - zs[j])
            pi, pj = verts[i], verts[j]
            verts.append([pi[n] + (pj[n] - pi[n]) * t for n in range(3)])
            zs.append(0.0)
            cut[k] = len(verts) - 1
        return cut[k]

    out = []
    for tag in tris:
        v = [int(_attr(tag, f"v{n}")) for n in (1, 2, 3)]
        side = [(-1 if zs[i] < -EPS else 1 if zs[i] > EPS else 0) for i in v]
        if not (-1 in side and 1 in side):
            out.append(tag)
            continue
        rest = _split_attrs(tag)
        # rotate (keeps the winding) so that a is the vertex on the plane, or the one alone on its side
        if 0 in side:
            r = side.index(0)
        else:
            r = next(k for k in range(3) if side[k] != side[(k + 1) % 3] and side[k] != side[(k + 2) % 3])
        a, b, c = v[r], v[(r + 1) % 3], v[(r + 2) % 3]
        if side[r] == 0:
            p = on_plane(b, c)
            polys = [(a, b, p), (a, p, c)]
        else:
            p, q = on_plane(a, b), on_plane(a, c)
            polys = [(a, p, q), (p, b, c), (p, c, q)]
        out += [f'<triangle v1="{x}" v2="{y}" v3="{z}"{rest}/>' for x, y, z in polys]
    for n, p in enumerate(verts):
        if zs[n] < 0:
            for k in range(3):
                p[k] -= zs[n] * dz[k]
    vx = "".join(f'<vertex x="{x:.7g}" y="{y:.7g}" z="{z:.7g}"/>' for x, y, z in verts)
    return f"<mesh><vertices>{vx}</vertices><triangles>{''.join(out)}</triangles></mesh>"


def _model_path(path: str | None) -> str:
    return (path or "/" + ROOT).lstrip("/")


def flatten_project(src: Path, dst: Path) -> list[str]:
    """Copy a 3MF and flatten every object sunk below the bed. Returns the names of the objects changed."""
    with zipfile.ZipFile(src) as z:
        names = set(z.namelist())
        files = {ROOT: z.read(ROOT).decode()}
        root = files[ROOT]
        items = {}
        for it in _ITEM.findall(root):
            items.setdefault(_attr(it, "objectid"), []).append(_mat(_attr(it, "transform")))
        jobs: dict[tuple[str, str], list[float]] = {}  # (file, object id) → world transform of its mesh
        for oid, ms in items.items():
            if len(ms) != 1:
                continue  # one mesh, several instances at different heights: leave it
            obj = next((o for o in _OBJ.finditer(root) if o[2] == oid), None)
            if not obj:
                continue
            if "<mesh" in obj[3]:
                jobs[(ROOT, oid)] = ms[0]
            for c in _COMP.findall(obj[3]):
                f = _model_path(_attr(c, "p:path"))
                if f in names:
                    jobs[(f, _attr(c, "objectid"))] = _mul(_mat(_attr(c, "transform")), ms[0])
        changed = []
        for (f, oid), m in jobs.items():
            if f not in files:
                files[f] = z.read(f).decode()
            xml = files[f]
            obj = next((o for o in _OBJ.finditer(xml) if o[2] == oid), None)
            if not obj or "<mesh" not in obj[3]:
                continue
            body = obj[3]
            mesh = re.search(r"<mesh>.*?</mesh>", body, re.S)
            new = flatten_mesh(mesh[0], m) if mesh else None
            if new is None:
                continue
            body = body[: mesh.start()] + new + body[mesh.end() :]
            files[f] = xml[: obj.start()] + obj[1] + body + obj[4] + xml[obj.end() :]
            changed.append(f"{f}#{oid}")
        if not changed:
            return []
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in z.infolist():
                data = (
                    files[info.filename].encode()
                    if info.filename in files and any(c.startswith(info.filename + "#") for c in changed)
                    else z.read(info.filename)
                )
                zout.writestr(info, data)
    return changed
