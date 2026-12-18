"""Test models: the "handy models" that ship with Orca (3DBenchy, calibration cubes …), ready to print.

The files are read from the Orca installation (next to its profiles), they are not part of Plateful. Taking one
stores it like an upload, so the normal print flow follows. Preview images are rendered here once (a small
software rasteriser, no extra packages) and cached in DATA_DIR/samples.
"""

from __future__ import annotations

import asyncio
import math
import re
import shutil
import sqlite3
import struct
import threading
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from . import config
from .auth import current_user
from .db import get_db

router = APIRouter(prefix="/api/samples", tags=["samples"])


@dataclass(frozen=True)
class Sample:
    id: str
    file: str
    title: str
    source: str
    license: str | None
    color: tuple[int, int, int]  # colour of the preview image
    # B9 "for learning": what to watch for (texts learnmodels.watch.<id> / learnmodels.check.<id>); False = only
    # in "more test models"
    learn: bool = False
    # where "what next" after the print leads (hash route of the web app), e.g. the fit calibration (K2)
    next: str | None = None


# Order = order in the app. License only where it is known; the files themselves carry none. The files are not
# shipped with Plateful: they come from the user's Orca installation, under the licence noted here (source:
# OrcaSlicer resources/handy_models; see THIRD_PARTY.md). Learning models only with a known free licence.
CATALOG = (
    Sample("benchy", "3DBenchy.3mf", "3DBenchy", "Creative Tools", "CC0 1.0", (226, 87, 76), learn=True),
    Sample("orca-cube", "OrcaCube_v2.3mf", "Orca Cube", "OrcaSlicer", "AGPL-3.0", (64, 160, 150), learn=True),
    Sample(
        "voron-cube",
        "Voron_Design_Cube_v7.3mf",
        "Voron Design Cube",
        "Voron Design",
        "GPL-3.0",
        (210, 60, 60),
        learn=True,
    ),
    Sample(
        "tolerance",
        "OrcaToleranceTest.stl",
        "Orca Tolerance Test",
        "OrcaSlicer",
        "AGPL-3.0",
        (90, 130, 200),
        learn=True,
        next="/more/calibrate",
    ),
    Sample(
        "stringhell",
        "Orca_stringhell.3mf",
        "Orca String Hell",
        "OrcaSlicer",
        "AGPL-3.0",
        (230, 160, 60),
        learn=True,
        next="/more/calibrate",
    ),
    Sample("fdmtest", "ksr_fdmtest_v4.3mf", "Ultimate Test Block", "Kickstarter", None, (150, 150, 160)),
    Sample("bunny", "Stanford_Bunny.3mf", "Stanford Bunny", "Stanford 3D Scanning Repository", None, (200, 170, 130)),
)
_BY_ID = {s.id: s for s in CATALOG}
_BY_FILE = {s.file: s for s in CATALOG}

THUMB_SIZE = 256
# Raise when the picture changes: cached images are rendered again
RENDER_VERSION = 1


def models_dir() -> Path:
    return Path(config.ORCA_MODELS)


def _path(s: Sample) -> Path:
    return models_dir() / s.file


def available() -> list[Sample]:
    return [s for s in CATALOG if _path(s).is_file()]


def _find(sample_id: str) -> Sample:
    s = _BY_ID.get(sample_id)
    if not s or not _path(s).is_file():
        raise HTTPException(404, {"code": "sample_not_found"})
    return s


def learn_info(file_name: str | None) -> dict | None:
    """For a print of a learning model (B9, by the stored file name): {id, title, next}; else None."""
    s = _BY_FILE.get(file_name or "")
    if not s or not s.learn:
        return None
    return {"id": s.id, "title": s.title, "next": s.next}


def learn_for_job(conn: sqlite3.Connection, job: dict) -> dict | None:
    r = conn.execute(
        "SELECT f.name FROM slices s JOIN files f ON f.id = s.file_id WHERE s.id = ?", (job.get("slice_id"),)
    ).fetchone()
    return learn_info(r[0]) if r else None


@router.get("")
def list_samples(user: dict = Depends(current_user)):
    return {
        "models": [
            {
                "id": s.id,
                "name": s.file,
                "title": s.title,
                "source": s.source,
                "license": s.license,
                "size": _path(s).stat().st_size,
                "learn": s.learn,
                "next": s.next,
            }
            for s in available()
        ]
    }


_render_lock = threading.Lock()


def thumbnail_path(s: Sample) -> Path:
    """Cached preview image, rendered on first use. Raises ValueError for a model without triangles."""
    src = _path(s)
    out = config.DATA_DIR / "samples" / f"{s.id}-{RENDER_VERSION}-{src.stat().st_size}.png"
    if out.exists():
        return out
    with _render_lock:
        if out.exists():
            return out
        png = render_png(load_triangles(src), THUMB_SIZE, s.color)
        out.parent.mkdir(parents=True, exist_ok=True)
        for old in out.parent.glob(f"{s.id}-*.png"):
            old.unlink(missing_ok=True)
        tmp = out.with_suffix(".tmp")
        tmp.write_bytes(png)
        tmp.replace(out)
    return out


@router.get("/{sample_id}/thumb.png")
async def sample_thumb(sample_id: str, user: dict = Depends(current_user)):
    s = _find(sample_id)
    try:
        p = await asyncio.to_thread(thumbnail_path, s)
    except (ValueError, OSError, zipfile.BadZipFile, ET.ParseError):
        raise HTTPException(404, {"code": "no_thumbnail"}) from None
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@router.post("/{sample_id}")
async def take_sample(sample_id: str, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Copy the test model into the user's files (an existing copy is reused) and return the file."""
    from .printing import store_model

    s = _find(sample_id)
    config.FILES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = config.FILES_DIR / f".sample-{user['id']}-{s.id}{Path(s.file).suffix}"
    try:
        await asyncio.to_thread(shutil.copyfile, _path(s), tmp)
        return await store_model(conn, user, tmp, s.file)
    finally:
        tmp.unlink(missing_ok=True)


# --- Reading meshes ------------------------------------------------------------------------

Tri = tuple[float, float, float, float, float, float, float, float, float]
_IDENT = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)


def load_triangles(path: Path) -> list[Tri]:
    if path.suffix.lower() == ".stl":
        return _stl(path)
    return _3mf(path)


def _stl(path: Path) -> list[Tri]:
    data = path.read_bytes()
    if len(data) >= 84:
        n = struct.unpack_from("<I", data, 80)[0]
        if len(data) == 84 + n * 50:
            rec = struct.Struct("<12x9f2x")
            return [rec.unpack_from(data, 84 + i * 50) for i in range(n)]
    nums = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", data)
    v = [float(x) for t in nums for x in t]
    return [tuple(v[i : i + 9]) for i in range(0, len(v) - 8, 9)]


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _matrix(text: str | None) -> tuple[float, ...]:
    if not text:
        return _IDENT
    v = tuple(float(x) for x in text.split())
    return v if len(v) == 12 else _IDENT


def _combine(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, ...]:
    """3MF matrices (row vectors, last row = translation): first a, then b."""
    out = []
    for r in range(4):
        row = a[r * 3 : r * 3 + 3] if r < 3 else a[9:12]
        for c in range(3):
            v = row[0] * b[c] + row[1] * b[3 + c] + row[2] * b[6 + c]
            out.append(v)
    out[9] += b[9]
    out[10] += b[10]
    out[11] += b[11]
    return tuple(out)


def _3mf(path: Path) -> list[Tri]:
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        parts: dict[str, dict] = {}

        def part(name: str) -> dict:
            name = name.lstrip("/")
            if name not in parts:
                parts[name] = _parse_model(z.read(name)) if name in names else {"objects": {}, "build": []}
            return parts[name]

        root = "3D/3dmodel.model"
        out: list[Tri] = []

        def emit(file: str, oid: str, m: tuple[float, ...], depth: int = 0) -> None:
            obj = part(file)["objects"].get(oid)
            if not obj or depth > 8:
                return
            verts, tris = obj["mesh"]
            if tris:
                a, b, c, d, e, f, g, h, i, tx, ty, tz = m
                w = [
                    (x * a + y * d + zz * g + tx, x * b + y * e + zz * h + ty, x * c + y * f + zz * i + tz)
                    for x, y, zz in verts
                ]
                for v1, v2, v3 in tris:
                    p, q, r = w[v1], w[v2], w[v3]
                    out.append((*p, *q, *r))
            for cfile, cid, cm in obj["components"]:
                emit(cfile or file, cid, _combine(cm, m), depth + 1)

        for oid, m in part(root)["build"]:
            emit(root, oid, m)
        return out


def _parse_model(data: bytes) -> dict:
    objects: dict[str, dict] = {}
    build: list = []
    cur = None
    verts: list = []
    tris: list = []
    for event, el in ET.iterparse(_Bytes(data), events=("start", "end")):
        tag = _local(el.tag)
        if event == "start":
            if tag == "object":
                cur = {"mesh": ([], []), "components": []}
                objects[el.get("id")] = cur
                verts, tris = cur["mesh"]
            continue
        if tag == "vertex":
            verts.append((float(el.get("x")), float(el.get("y")), float(el.get("z"))))
        elif tag == "triangle":
            tris.append((int(el.get("v1")), int(el.get("v2")), int(el.get("v3"))))
        elif tag == "component" and cur is not None:
            path = next((v for k, v in el.attrib.items() if _local(k) == "path"), None)
            cur["components"].append((path, el.get("objectid"), _matrix(el.get("transform"))))
        elif tag == "item":
            build.append((el.get("objectid"), _matrix(el.get("transform"))))
        elif tag == "object":
            cur = None
        el.clear()
    return {"objects": objects, "build": build}


class _Bytes:
    """File-like object over bytes (ET.iterparse wants read())."""

    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def read(self, n: int = -1) -> bytes:
        end = len(self.data) if n < 0 else self.pos + n
        chunk = self.data[self.pos : end]
        self.pos += len(chunk)
        return chunk


# --- Rendering ----------------------------------------------------------------------------


def render_png(
    tris: list[Tri],
    size: int,
    color: tuple[int, int, int],
    azimuth: float = -35.0,
    elevation: float = 28.0,
    ss: int = 2,
) -> bytes:
    """Shaded view from the front left and above, transparent background, edges smoothed (supersampling)."""
    if not tris:
        raise ValueError("empty")
    W = size * ss
    ca, sa = math.cos(math.radians(azimuth)), math.sin(math.radians(azimuth))
    ce, se = math.cos(math.radians(elevation)), math.sin(math.radians(elevation))
    # light from the upper left, a little from the front (camera space: x right, y up, z towards the viewer)
    lx, ly, lz = -0.45, 0.65, 0.62
    ln = math.sqrt(lx * lx + ly * ly + lz * lz)
    lx, ly, lz = lx / ln, ly / ln, lz / ln

    def view(x, y, z):
        x1, y1 = x * ca - y * sa, x * sa + y * ca
        return x1, y1 * se + z * ce, -y1 * ce + z * se  # screen x, screen y (up), depth (towards the viewer)

    cam = [(view(t[0], t[1], t[2]), view(t[3], t[4], t[5]), view(t[6], t[7], t[8])) for t in tris]
    xs = [p[0] for t in cam for p in t]
    ys = [p[1] for t in cam for p in t]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    span = max(x1 - x0, y1 - y0) or 1.0
    k = W * 0.9 / span
    ox = (W - (x1 - x0) * k) / 2 - x0 * k
    oy = (W - (y1 - y0) * k) / 2 + y1 * k  # screen y grows downwards

    zbuf = [-math.inf] * (W * W)
    shade = [0.0] * (W * W)
    for (ax, ay, az), (bx, by, bz), (cx, cy, cz) in cam:
        # normal (camera space) for culling and light
        ux, uy, uz = bx - ax, by - ay, bz - az
        vx, vy, vz = cx - ax, cy - ay, cz - az
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        if nz <= 0:
            continue  # facing away
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        light = 0.32 + 0.68 * max(0.0, (nx * lx + ny * ly + nz * lz) / nl)
        # to pixels
        px0, py0 = ax * k + ox, oy - ay * k
        px1, py1 = bx * k + ox, oy - by * k
        px2, py2 = cx * k + ox, oy - cy * k
        area = (px1 - px0) * (py2 - py0) - (px2 - px0) * (py1 - py0)
        if area == 0:
            continue
        minx = max(int(min(px0, px1, px2)), 0)
        maxx = min(int(max(px0, px1, px2)) + 1, W - 1)
        miny = max(int(min(py0, py1, py2)), 0)
        maxy = min(int(max(py0, py1, py2)) + 1, W - 1)
        inv = 1.0 / area
        for py in range(miny, maxy + 1):
            sy = py + 0.5
            base = py * W
            for px in range(minx, maxx + 1):
                sx = px + 0.5
                w0 = ((px1 - sx) * (py2 - sy) - (px2 - sx) * (py1 - sy)) * inv
                w1 = ((px2 - sx) * (py0 - sy) - (px0 - sx) * (py2 - sy)) * inv
                w2 = 1.0 - w0 - w1
                if w0 < 0 or w1 < 0 or w2 < 0:
                    continue
                z = w0 * az + w1 * bz + w2 * cz
                i = base + px
                if z > zbuf[i]:
                    zbuf[i] = z
                    shade[i] = light

    r0, g0, b0 = color
    rows = bytearray()
    n = ss * ss
    for y in range(size):
        rows.append(0)  # PNG filter: none
        for x in range(size):
            cover = 0
            tot = 0.0
            for dy in range(ss):
                i = (y * ss + dy) * W + x * ss
                for dx in range(ss):
                    if zbuf[i + dx] != -math.inf:
                        cover += 1
                        tot += shade[i + dx]
            if not cover:
                rows += b"\0\0\0\0"
                continue
            s = tot / cover
            rows += bytes((min(255, int(r0 * s)), min(255, int(g0 * s)), min(255, int(b0 * s)), 255 * cover // n))
    return _png(size, size, bytes(rows))


def _png(w: int, h: int, raw: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )
