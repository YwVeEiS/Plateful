"""Adaptive layer height per object: fine layers where the surface is flat or curved, coarse ones on steep walls.

Like the "Adaptive" and "Smooth" buttons of Orca's variable layer height dialog: the algorithm follows Slic3r's
SlicingAdaptive (layer height from the slope of every face crossing the layer, triangle area error metric), then a
Gaussian smoothing that leans towards thinner layers. Written here from the idea, not copied.

Orca reads the result from Metadata/layer_heights_profile.txt in the 3MF: one line per object,
"object_id=<n>|z0;h0;z1;h1;…" (n = order of the first build item per object, 1-based, like the height ranges).
Checked with Snapmaker Orca 2.4.2 (CLI): Orca drops a profile without a word unless
- it ends exactly (± 0.001 mm) at the object's height after placing and scaling,
- it starts with the first layer (0, first; first, h; …) and has at least three pairs.
So the profile is computed at slice time from the finished 3MF (after edit, parts and shrinkage).

Height ranges with their own layer height win: their z band keeps that height (the profile would override it).
A prime tower needs the same profile on every object ("The prime tower is only supported if all objects have the
same variable layer height"): then every object gets one shared profile, at each height the finest layer of all
adaptive objects, with a knot at every object's height so that each object's profile is a prefix of the tallest one.
"""

from __future__ import annotations

import json
import math
import re
import zipfile
from array import array
from bisect import bisect_right
from pathlib import Path

from . import files3d

LAYER_FILE = "Metadata/layer_heights_profile.txt"
INFO_FILE = "adaptive.json"  # in the work folder: what was written (preview, retry with a shared profile)
QUALITY = 0.5  # 0 = finest, 1 = fastest (Orca's slider)
SMOOTH_RADIUS = 5  # layers (Orca's default)
RES = 0.01  # mm per z bucket
EPS = 1e-4
MAX_FACES = 2_000_000

_MODEL = "3D/3dmodel.model"
_OBJ = re.compile(r'(<object\b[^>]*\bid="(\d+)"[^>]*>)(.*?)(</object>)', re.S)
_ITEM = re.compile(r"<item\b[^>]*?/?>", re.S)
_COMP = re.compile(r"<component\b[^>]*?/>", re.S)
_VERT = re.compile(r"<vertex\b([^>]*)/>")
_TRI = re.compile(r"<triangle\b([^>]*)/>")
_XYZ = re.compile(r'\b([xyz])="([^"]*)"')
_V123 = re.compile(r'\bv([123])="(\d+)"')
_CFG_OBJ = re.compile(r'<object id="([^"]*)">(.*?)</object>', re.S)
_SUBTYPE = re.compile(r'<part\b[^>]*\bsubtype="([^"]*)"')


def clean(raw) -> dict | None:
    """Adaptive layer height from the web app: {"quality": 0…1} or None (off)."""
    if raw is None or raw is False:
        return None
    if not isinstance(raw, dict):
        raise ValueError
    q = raw.get("quality", QUALITY)
    if isinstance(q, bool):
        raise ValueError
    q = float(q)
    if not 0 <= q <= 1:
        raise ValueError
    return {"quality": round(q, 3)}


# --- limits ---------------------------------------------------------------------------------------


def _num(v, default: float) -> float:
    if isinstance(v, list):
        v = v[0] if v else None
    try:
        n = float(str(v).strip().rstrip("%"))
    except (TypeError, ValueError):
        return default
    return n if math.isfinite(n) and n > 0 else default


def limits(settings: dict) -> dict:
    """first layer, normal layer height and the printer's smallest and largest one (machine + process values)."""
    nozzle = _num(settings.get("nozzle_diameter"), 0.4)
    lo = _num(settings.get("min_layer_height"), 0.07)
    hi = _num(settings.get("max_layer_height"), round(nozzle * 0.75, 2))
    lo, hi = max(0.02, min(lo, hi)), max(lo, hi)
    nominal = min(max(_num(settings.get("layer_height"), 0.2), lo), hi)
    first = _num(settings.get("initial_layer_print_height"), nominal)
    return {"first": first, "layer": nominal, "min": lo, "max": hi}


# --- the algorithm --------------------------------------------------------------------------------


class Faces:
    """Slope per z band of a mesh: for every RES bucket the smallest layer height any face crossing it allows,
    plus the heights of flat faces (layers end exactly there)."""

    def __init__(self, tris, z0: float, height: float, deviation: float, hmax: float):
        n = int(height / RES) + 2
        self.need = array("d", [math.inf]) * n
        flats: set[float] = set()
        for i in range(0, len(tris) - 8, 9):
            ax, ay, az, bx, by, bz, cx, cy, cz = tris[i : i + 9]
            ux, uy, uz = bx - ax, by - ay, bz - az
            vx, vy, vz = cx - ax, cy - ay, cz - az
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            ln = math.sqrt(nx * nx + ny * ny + nz * nz)
            if ln < 1e-12:
                continue
            zlo, zhi = min(az, bz, cz) - z0, max(az, bz, cz) - z0
            if zhi - zlo < EPS:
                if 0 < zlo < height - EPS:
                    flats.add(round(zlo, 4))
                continue
            cos = abs(nz) / ln
            if cos <= 1e-5:
                continue  # vertical: no limit
            sin = math.sqrt(max(0.0, 1 - cos * cos))
            h = deviation * math.sqrt(sin / cos)  # triangle area error metric (Slic3r)
            if h >= hmax:
                continue
            b0, b1 = max(0, int(zlo / RES)), min(n - 1, int(math.ceil(zhi / RES)))
            need = self.need
            for b in range(b0, b1):
                if h < need[b]:
                    need[b] = h
        self.flats = sorted(flats)

    def next_height(self, z: float, hmin: float, hmax: float) -> float:
        """Height of the layer starting at z."""
        h = hmax
        b = max(0, int(z / RES))
        need = self.need
        while b < len(need) and b * RES < z + h - EPS:
            mh = need[b]
            if mh < h:
                start = b * RES - z
                if start > EPS and mh < start:
                    h = start  # a flatter face only starts above: end the layer below it
                    break
                h = mh
            b += 1
        h = max(h, hmin)
        k = bisect_right(self.flats, z + EPS)
        if k < len(self.flats) and self.flats[k] < z + h - EPS:
            h = max(self.flats[k] - z, hmin)  # end the layer on a flat face
        return h


def deviation(quality: float, lim: dict) -> float:
    """Allowed error: 0 → the smallest layer height, 0.5 → the normal one, 1 → the largest one."""
    q = min(max(quality, 0.0), 1.0)
    if q < 0.5:
        return lim["min"] + (lim["layer"] - lim["min"]) * 2 * q
    return lim["max"] + (lim["layer"] - lim["max"]) * 2 * (1 - q)


def _fixed_at(fixed: list[tuple[float, float, float]], z: float):
    for lo, hi, h in fixed:
        if lo - EPS <= z < hi - EPS:
            return lo, hi, h
    return None


def layers(
    tris, quality: float, lim: dict, fixed: list[tuple[float, float, float]] | None = None
) -> tuple[list[tuple[float, float]], float]:
    """Layers (bottom z, height) of a mesh (flat triangles, 9 numbers each, world coordinates), and its height.
    The first layer stays as it is; fixed: z bands (from, to, height) of height ranges that keep their height."""
    zs = tris[2::3]
    if not zs:
        return [], 0.0
    z0 = min(zs)
    height = max(zs) - z0
    fixed = sorted(fixed or [])
    out = [(0.0, lim["first"])]
    if height <= lim["first"] + EPS:
        return out, height
    faces = Faces(tris, z0, height, deviation(quality, lim), lim["max"])
    z = lim["first"]
    while z < height - EPS:
        f = _fixed_at(fixed, z)
        if f:
            h = min(f[2], f[1] - z) if f[1] - z > lim["min"] else f[2]
        else:
            h = faces.next_height(z, lim["min"], lim["max"])
            nxt = next((band for band in fixed if band[0] > z + EPS), None)
            if nxt is not None and z + h > nxt[0] + EPS:
                # don't run into a fixed band: end on it, or start it a little early instead of a sliver
                h = nxt[0] - z if nxt[0] - z >= lim["min"] / 2 else nxt[2]
        h = max(h, 0.01)
        out.append((round(z, 6), round(h, 6)))
        z += h
    return out, height


def _kernel(radius: int) -> list[float]:
    sigma = 0.3 * (radius - 1) + 0.8
    return [math.exp(-((i - radius) ** 2) / (2 * sigma * sigma)) for i in range(2 * radius + 1)]


def smooth(
    lay: list[tuple[float, float]],
    lim: dict,
    radius: int = SMOOTH_RADIUS,
    fixed: list[tuple[float, float, float]] | None = None,
) -> list[tuple[float, float]]:
    """Gaussian blur over the layer heights that leans towards thin layers (a thin layer weighs more), like
    Orca's "Smooth". The first layer and the layers of fixed bands stay."""
    if len(lay) < 7:
        return list(lay)
    radius = max(1, radius)
    kern = _kernel(radius)
    span = lim["max"] - lim["min"] or 1.0
    out = [lay[0]]
    for i in range(1, len(lay)):
        z, h = lay[i]
        if fixed and _fixed_at(fixed, z):
            out.append((z, h))
            continue
        total = weights = 0.0
        for j in range(max(1, i - radius), min(len(lay), i + radius + 1)):
            hj = lay[j][1]
            w = kern[j - i + radius] * math.sqrt(max(lim["max"] - hj, 0.0) / span + 1e-3)
            total += w * hj
            weights += w
        s = total / weights if weights else h
        out.append((z, round(min(max(s, lim["min"]), lim["max"]), 6)))
    return out


def profile(lay: list[tuple[float, float]], height: float) -> list[float]:
    """Orca's profile values z0;h0;z1;h1;… ending exactly at the object's height."""
    vals: list[float] = []
    for z, h in lay:
        if z < height - EPS:
            vals += [z, h]
    if len(vals) < 2:
        return []
    # the first layer as Slic3r writes it: (0, first), (first, first)
    if len(vals) < 4 or abs(vals[2] - vals[1]) > EPS:
        vals[2:2] = [vals[1], vals[1]]
    vals += [height, vals[-1]]
    return vals


def compute(tris, quality: float, lim: dict, fixed=None) -> tuple[list[float], float]:
    lay, height = layers(tris, quality, lim, fixed)
    if height <= lim["first"] + EPS:
        return [], height
    return profile(smooth(lay, lim, fixed=fixed), height), height


def at(vals: list[float], z: float) -> float:
    """Layer height of a profile at z (linear between the knots, as Orca reads it)."""
    for i in range(0, len(vals) - 2, 2):
        z0, h0, z1, h1 = vals[i : i + 4]
        if z0 - EPS <= z <= z1 + EPS:
            return h0 if z1 - z0 < EPS else h0 + (h1 - h0) * (z - z0) / (z1 - z0)
    return vals[-1]


def shared(objects: list[dict], lim: dict) -> dict[int, list[float]]:
    """One profile for all objects (prime tower): at every height the finest layer of the adaptive objects, the
    normal layer height where none of them reaches. Knots at every layer of every profile and every object's
    height, so each object gets a prefix of the same list ending on one of its knots."""
    knots = {round(o["height"], 6) for o in objects}
    top = max(knots)
    for o in objects:
        if o.get("profile"):
            knots.update(round(z, 6) for z in o["profile"][2::2])
            if o["height"] + 0.002 < top:
                knots.add(round(o["height"] + 0.001, 6))  # above it the normal height again, not a ramp
    zs = sorted(z for z in knots if z > lim["first"] + EPS)
    vals = [0.0, lim["first"], lim["first"], lim["first"]]
    for z in zs:
        hs = [at(o["profile"], z) for o in objects if o.get("profile") and z <= o["height"] + EPS]
        vals += [z, round(min(hs), 6) if hs else lim["layer"]]
    out = {}
    for o in objects:
        h = round(o["height"], 6)
        cut = next(i for i in range(0, len(vals), 2) if abs(vals[i] - h) < 1e-6)
        out[o["index"]] = vals[: cut + 2]
    return out


# --- the 3MF --------------------------------------------------------------------------------------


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


def _parse_mesh(body: str) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    verts = []
    for v in _VERT.finditer(body):
        d = dict(_XYZ.findall(v[1]))
        verts.append((float(d["x"]), float(d["y"]), float(d["z"])))
    tris = []
    n = len(verts)
    for t in _TRI.finditer(body):
        d = dict(_V123.findall(t[1]))
        try:
            a, b, c = int(d["1"]), int(d["2"]), int(d["3"])
        except KeyError:
            continue
        if a < n and b < n and c < n:
            tris.append((a, b, c))
    if len(tris) > MAX_FACES:
        raise ValueError("too many faces")
    return verts, tris


def _world(verts, m: list[float]) -> list[tuple[float, float, float]]:
    return [
        (
            x * m[0] + y * m[3] + z * m[6] + m[9],
            x * m[1] + y * m[4] + z * m[7] + m[10],
            x * m[2] + y * m[5] + z * m[8] + m[11],
        )
        for x, y, z in verts
    ]


def build_order(z: zipfile.ZipFile) -> list[tuple[str, list[list[float]]]]:
    """Objects in Orca's numbering (order of the first build item) with the transforms of all their items."""
    root = z.read(_MODEL).decode("utf-8", errors="ignore")
    build = re.search(r"<build\b[^>]*>(.*?)</build>", root, re.S)
    out: dict[str, list[list[float]]] = {}
    for it in _ITEM.findall(build[1] if build else ""):
        oid = _attr(it, "objectid")
        if oid:
            out.setdefault(oid, []).append(_mat(_attr(it, "transform")))
    return list(out.items())


def object_meshes(path: Path) -> list[dict]:
    """Per object (Orca's numbering): its printing parts (no modifiers, cut-outs, support painting volumes) as
    flat world triangles of its first build item, and the height of every item."""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        files = {_MODEL: z.read(_MODEL).decode("utf-8", errors="ignore")}
        cfg = z.read(files3d.MODEL_CFG).decode("utf-8", errors="ignore") if files3d.MODEL_CFG in names else ""
        subtypes = {m[1]: _SUBTYPE.findall(m[2]) for m in _CFG_OBJ.finditer(cfg)}

        def body_of(f: str, oid: str) -> str | None:
            if f not in files:
                if f not in names:
                    return None
                files[f] = z.read(f).decode("utf-8", errors="ignore")
            o = next((o for o in _OBJ.finditer(files[f]) if o[2] == oid), None)
            return o[3] if o else None

        out = []
        for index, (oid, items) in enumerate(build_order(z), start=1):
            body = body_of(_MODEL, oid) or ""
            pieces: list[tuple[str, list[float]]] = []  # (mesh body, transform within the object)
            if "<mesh" in body:
                pieces.append((body, _mat(None)))
            kinds = subtypes.get(oid, [])
            for k, c in enumerate(_COMP.findall(body)):
                if k < len(kinds) and kinds[k] != "normal_part":
                    continue
                f = (_attr(c, "p:path") or "/" + _MODEL).lstrip("/")
                sub = body_of(f, _attr(c, "objectid") or "")
                if sub and "<mesh" in sub:
                    pieces.append((sub, _mat(_attr(c, "transform"))))
            meshes = [(_parse_mesh(b), m) for b, m in pieces]
            tris = array("d")
            for (verts, faces), m in meshes:
                w = _world(verts, _mul(m, items[0]))
                for i, j, k in faces:
                    tris.extend((*w[i], *w[j], *w[k]))
            heights = []
            for item in items:
                zs = [
                    x * t[2] + y * t[5] + z * t[8] + t[11]
                    for (verts, _), m in meshes
                    for t in [_mul(m, item)]
                    for x, y, z in verts
                ]
                heights.append(max(zs) - min(zs) if zs else 0.0)
            out.append({"index": index, "oid": oid, "tris": tris, "heights": heights})
        return out


def _read_profiles(z: zipfile.ZipFile) -> dict[int, str]:
    if LAYER_FILE not in z.namelist():
        return {}
    out = {}
    for line in z.read(LAYER_FILE).decode("utf-8", errors="ignore").splitlines():
        m = re.match(r"object_id=(\d+)\|(.*)", line.strip())
        if m:
            out[int(m[1])] = m[2]
    return out


def write_profiles(
    src: Path, dst: Path, profiles: dict[int, list[float]], drop: set[int] | frozenset[int] = frozenset()
) -> None:
    """Copy a 3MF with these profiles (object number → values); the file's own profiles of other objects stay,
    those in drop go."""
    with zipfile.ZipFile(src) as zin:
        lines = {k: v for k, v in _read_profiles(zin).items() if k not in drop}
        for k, vals in profiles.items():
            lines[k] = ";".join(f"{v:.6f}" for v in vals)
        text = "".join(f"object_id={k}|{v}\n" for k, v in sorted(lines.items()))
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                if info.filename != LAYER_FILE:
                    zout.writestr(info, zin.read(info.filename))
            if text:
                zout.writestr(LAYER_FILE, text)


def apply(
    inp: Path,
    wanted: dict[str, dict],
    lim: dict,
    share: bool,
    workdir: Path,
) -> dict:
    """Compute and write the profiles into the 3MF inp (in place). wanted: object id → {"quality", "fixed"}.
    share: a prime tower will be built, all objects get one profile. Returns what was done (also in INFO_FILE)."""
    objs = object_meshes(inp)
    info: dict = {"limits": lim, "shared": False, "objects": [], "skipped": []}
    profiles: dict[int, list[float]] = {}
    for o in objs:
        h = o["heights"][0] if o["heights"] else 0.0
        entry = {"index": o["index"], "oid": o["oid"], "height": round(h, 6), "profile": None}
        w = wanted.get(o["oid"])
        if w:
            if any(abs(x - h) > 1e-3 for x in o["heights"]):
                info["skipped"].append({"oid": o["oid"], "reason": "copies"})  # one profile can't fit both
            else:
                vals, _ = compute(o["tris"], w["quality"], lim, w.get("fixed"))
                if vals:
                    entry["profile"] = vals
                    profiles[o["index"]] = vals
        info["objects"].append(entry)
    if profiles and share and len(objs) > 1:
        profiles = shared(info["objects"], lim)
        info["shared"] = True
        for e in info["objects"]:
            e["profile"] = profiles[e["index"]]
    if profiles:
        tmp = inp.with_name(inp.stem + ".adaptive.3mf")
        # an edit makes the file's own profiles stale: the objects we touch get ours, the others keep theirs
        write_profiles(inp, tmp, profiles, drop=set(profiles))
        tmp.replace(inp)
    (workdir / INFO_FILE).write_text(json.dumps(info), encoding="utf-8")
    return info


def share_written(inp: Path, workdir: Path) -> bool:
    """Orca refused different profiles because of the prime tower: write one shared profile. False = nothing to do."""
    try:
        info = json.loads((workdir / INFO_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if info.get("shared") or not any(o.get("profile") for o in info["objects"]) or len(info["objects"]) < 2:
        return False
    profiles = shared(info["objects"], info["limits"])
    tmp = inp.with_name(inp.stem + ".adaptive.3mf")
    write_profiles(inp, tmp, profiles, drop=set(profiles))
    tmp.replace(inp)
    info["shared"] = True
    for e in info["objects"]:
        e["profile"] = profiles[e["index"]]
    (workdir / INFO_FILE).write_text(json.dumps(info), encoding="utf-8")
    return True
