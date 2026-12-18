"""Upload, slice and print models: files, slice jobs, print jobs with a queue.

Flow: upload a file → slice job (runs in the background, a new one replaces the old one of the same
file) → print job: print now (after "Plate is clear"), queue or only upload.
Progress comes over the live channel (`slice`, `job`).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import dataclasses
import gzip
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from python_multipart.multipart import MultipartParseError, MultipartParser, parse_options_header
from starlette.requests import ClientDisconnect

from . import config, db, push, spools, stats, userprofiles
from .auth import current_user
from .db import get_app_settings, get_db, row, rows, transaction
from .engine import catalog, device, files3d, layers, nozzle, objects, scene, slicer
from .live import hub
from .printers.base import BUSY, PrinterError
from .printers.manager import load_row, manager

log = logging.getLogger("plateful.printing")
router = APIRouter(prefix="/api", tags=["printing"])

_slice_tasks: dict[int, asyncio.Task] = {}
_job_tasks: dict[int, asyncio.Task] = {}


def _now() -> str:
    from .auth import iso, now_utc

    return iso(now_utc())


# --- Files ----------------------------------------------------------------------------


def file_dir(file_id: int) -> Path:
    return config.FILES_DIR / str(file_id)


def public_file(r: dict) -> dict:
    return {
        "id": r["id"],
        "name": r["name"],
        "ext": r["ext"],
        "size": r["size"],
        "analysis": json.loads(r["analysis"] or "{}"),
        "created_at": r["created_at"],
        "favorite": bool(r.get("favorite")),
    }


def _get_file(conn, file_id: int, user: dict) -> dict:
    r = row(conn.execute("SELECT * FROM files WHERE id = ? AND deleted_at IS NULL", (file_id,)))
    if not r or (r["user_id"] != user["id"] and user["role"] != "admin"):
        raise HTTPException(404, {"code": "file_not_found"})
    return r


def model_path(r: dict) -> Path:
    return file_dir(r["id"]) / f"model{r['ext']}"


def _sha256(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


async def store_model(conn, user: dict, tmp: Path, name: str, digest: tuple[str, int] | None = None) -> dict:
    """Take a fully downloaded file as a model (upload and open from link). Moves or deletes tmp.
    digest: (sha256, size) when the caller already hashed the file while receiving it."""
    ext = Path(name).suffix.lower()
    if ext not in files3d.EXTENSIONS:
        raise HTTPException(400, {"code": "file_type"})
    if digest is None:
        digest = await asyncio.to_thread(_sha256, tmp)  # large files must not block the event loop
    digest, size = digest
    same = row(
        conn.execute(
            "SELECT * FROM files WHERE user_id = ? AND sha256 = ? AND name = ? AND deleted_at IS NULL",
            (user["id"], digest, name),
        )
    )
    if same and model_path(same).exists():
        return public_file(same)
    try:
        analysis = await asyncio.to_thread(files3d.analyze, tmp, name)
    except files3d.FileError as e:
        raise HTTPException(400, {"code": e.code}) from None
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO files(user_id, name, ext, size, sha256, analysis) VALUES (?,?,?,?,?,?)",
            (user["id"], name, ext, size, digest, json.dumps(analysis)),
        )
        fid = cur.lastrowid
    file_dir(fid).mkdir(parents=True, exist_ok=True)
    shutil.move(tmp, file_dir(fid) / f"model{ext}")
    if ext == ".stl":
        pack_stl_later(file_dir(fid) / f"model{ext}")
    return public_file(row(conn.execute("SELECT * FROM files WHERE id = ?", (fid,))))


# --- Streaming upload ------------------------------------------------------------------
# The multipart body goes straight into the target file and the SHA-256 is computed on the way: one write,
# no spool file in /tmp, no copy, no second read for the hash.

UPLOAD_FLUSH = 1024 * 1024  # write and hash in a worker thread once this much has come in
FORM_OVERHEAD = 64 * 1024  # boundary and part headers on top of the file itself


def _write_hash(out, h, parts: list) -> None:
    for b in parts:
        h.update(b)
        out.write(b)


async def receive_upload(
    request: Request, dest: Path, default_name: str, check_name: Callable[[str], None]
) -> tuple[str, tuple[str, int]]:
    """Stream the form field "file" of a multipart request into dest. Returns (file name, (sha256, size)).

    check_name raises for an unwanted name as soon as the part header is read, before any data is stored.
    Limit MAX_UPLOAD_MB (413, also up front from Content-Length). dest is left behind on errors: the caller
    deletes it."""
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    too_big = HTTPException(413, {"code": "file_too_big", "max_mb": config.MAX_UPLOAD_MB})
    ctype, opts = parse_options_header(request.headers.get("content-type"))
    boundary = opts.get(b"boundary")
    if ctype != b"multipart/form-data" or not boundary:
        raise HTTPException(422, {"code": "no_file"})
    try:
        declared = int(request.headers.get("content-length") or 0)
    except ValueError:
        declared = 0
    if declared > limit + FORM_OVERHEAD:
        raise too_big

    st = {
        "field": b"",
        "value": b"",
        "headers": {},
        "in_file": False,
        "name": None,
        "done": False,
        "size": 0,
        "pending": [],
        "pending_len": 0,
    }

    def part_begin():
        st["headers"] = {}

    def header_field(data, start, end):
        st["field"] += data[start:end]

    def header_value(data, start, end):
        st["value"] += data[start:end]

    def header_end():
        st["headers"][st["field"].lower()] = st["value"]
        st["field"] = st["value"] = b""

    def headers_finished():
        _, disp = parse_options_header(st["headers"].get(b"content-disposition"))
        if disp.get(b"name") == b"file" and b"filename" in disp and st["name"] is None:
            name = Path(disp[b"filename"].decode("utf-8", "replace")).name[:200] or default_name
            check_name(name)
            st["name"] = name
            st["in_file"] = True

    def part_data(data, start, end):
        if not st["in_file"]:
            return
        st["size"] += end - start
        if st["size"] > limit:
            raise too_big
        st["pending"].append(memoryview(data)[start:end])
        st["pending_len"] += end - start

    def part_end():
        if st["in_file"]:
            st["in_file"] = False
            st["done"] = True

    parser = MultipartParser(
        boundary,
        {
            "on_part_begin": part_begin,
            "on_header_field": header_field,
            "on_header_value": header_value,
            "on_header_end": header_end,
            "on_headers_finished": headers_finished,
            "on_part_data": part_data,
            "on_part_end": part_end,
        },
    )
    h = hashlib.sha256()
    with open(dest, "wb") as out:
        try:
            async for chunk in request.stream():
                parser.write(chunk)
                if st["pending_len"] >= UPLOAD_FLUSH:
                    parts, st["pending"], st["pending_len"] = st["pending"], [], 0
                    await asyncio.to_thread(_write_hash, out, h, parts)
            parser.finalize()
        except ClientDisconnect:
            raise HTTPException(400, {"code": "upload_aborted"}) from None
        except MultipartParseError:
            raise HTTPException(400, {"code": "upload_broken"}) from None
        if not st["done"]:
            raise HTTPException(
                422 if st["name"] is None else 400, {"code": "no_file" if st["name"] is None else "upload_aborted"}
            )
        await asyncio.to_thread(_write_hash, out, h, st["pending"])
    return st["name"], (h.hexdigest(), st["size"])


def refresh_analyses() -> int:
    """Re-evaluate 3MF files with an older analysis (e.g. filaments per plate). Runs in the background on start."""
    conn = db.connect()
    n = 0
    try:
        for r in conn.execute(
            "SELECT id, name, ext, analysis FROM files WHERE deleted_at IS NULL AND ext = '.3mf'"
        ).fetchall():
            old = json.loads(r["analysis"] or "{}")
            if old.get("v", 1) >= files3d.ANALYSIS_VERSION or not model_path(r).exists():
                continue
            try:
                new = files3d.analyze(model_path(r), r["name"])
            except (files3d.FileError, OSError, zipfile.BadZipFile):
                continue
            with transaction(conn):
                conn.execute("UPDATE files SET analysis = ? WHERE id = ?", (json.dumps(new), r["id"]))
            n += 1
    finally:
        conn.close()
    return n


@router.post("/files")
async def upload_file(request: Request, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    def check(name: str) -> None:
        if Path(name).suffix.lower() not in files3d.EXTENSIONS:
            raise HTTPException(400, {"code": "file_type"})

    config.FILES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = config.FILES_DIR / f".upload-{user['id']}-{secrets.token_urlsafe(8)}"
    try:
        name, digest = await receive_upload(request, tmp, "modell.stl", check)
        return await store_model(conn, user, tmp, name, digest)
    finally:
        tmp.unlink(missing_ok=True)


# Library: per file when it was last printed, how often it finished and which slice "Print again" preselects
_LIBRARY_SQL = """
SELECT f.*,
  (SELECT MAX(COALESCE(j.started_at, j.created_at)) FROM jobs j JOIN slices s ON s.id = j.slice_id
    WHERE s.file_id = f.id AND j.status IN ('printing', 'done')) AS last_printed,
  (SELECT COUNT(*) FROM jobs j JOIN slices s ON s.id = j.slice_id
    WHERE s.file_id = f.id AND j.status = 'done') AS prints,
  COALESCE(
    (SELECT j.slice_id FROM jobs j JOIN slices s ON s.id = j.slice_id
      WHERE s.file_id = f.id AND j.status NOT IN ('cancelled', 'failed') ORDER BY j.id DESC LIMIT 1),
    (SELECT s.id FROM slices s WHERE s.file_id = f.id AND s.status = 'done' ORDER BY s.id DESC LIMIT 1)
  ) AS again_slice
FROM files f
WHERE f.user_id = ? AND f.deleted_at IS NULL AND f.kind = 'model'
"""
_LIBRARY_SORT = {
    "recent": "MAX(COALESCE(last_printed, ''), f.created_at) DESC, f.id DESC",
    "added": "f.id DESC",
    "name": "f.name COLLATE NOCASE, f.id DESC",
    "printed": "prints DESC, last_printed DESC, f.id DESC",
}


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# jobs that count as "printed" (as for last_printed above)
_PRINTED = (
    "EXISTS (SELECT 1 FROM jobs j JOIN slices s ON s.id = j.slice_id "
    "WHERE s.file_id = f.id AND j.status IN ('printing', 'done'))"
)
_LIBRARY_FILTER = {
    "all": "",
    "favorites": " AND f.favorite = 1",
    "printed": f" AND {_PRINTED}",
    "never": f" AND NOT {_PRINTED}",
}
# search also in the earlier prints: printer name and the materials of the slice result
_SEARCH = """ AND (f.name LIKE ? ESCAPE '\\' OR EXISTS (
  SELECT 1 FROM jobs j JOIN slices s ON s.id = j.slice_id LEFT JOIN printers p ON p.id = j.printer_id
  WHERE s.file_id = f.id AND (p.name LIKE ? ESCAPE '\\' OR EXISTS (
    SELECT 1 FROM json_each(CASE WHEN json_valid(s.result) THEN s.result ELSE '{}' END, '$.filament_types') m
    WHERE m.value LIKE ? ESCAPE '\\'))))"""


@router.get("/files")
def list_files(
    q: str = "",
    sort: Literal["recent", "added", "name", "printed"] = "recent",
    filter: Literal["all", "favorites", "printed", "never"] = "all",
    limit: int = Query(default=200, ge=1, le=1000),
    user: dict = Depends(current_user),
    conn: sqlite3.Connection = Depends(get_db),
):
    sql = _LIBRARY_SQL + _LIBRARY_FILTER[filter]
    args: list = [user["id"]]
    q = q.strip()[:100]
    if q:
        sql += _SEARCH
        args += [_like(q)] * 3
    sql += f" ORDER BY {_LIBRARY_SORT[sort]} LIMIT ?"
    args.append(limit)
    out = []
    for r in rows(conn.execute(sql, args)):
        f = public_file(r)
        f.update(last_printed=r["last_printed"], prints=r["prints"], again_slice=r["again_slice"])
        out.append(f)
    return {"files": out}


@router.get("/files/{file_id}")
def get_file(file_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return public_file(_get_file(conn, file_id, user))


@router.get("/files/{file_id}/model")
async def get_model(
    file_id: int, request: Request, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    r = _get_file(conn, file_id, user)
    path = model_path(r)
    headers = {"Cache-Control": "private, max-age=86400"}
    if r["ext"] != ".stl":  # 3MF is a ZIP already
        return FileResponse(path, filename=r["name"], headers=headers)
    headers["Vary"] = "Accept-Encoding"
    gz = stl_gz(path)
    if gz and "gzip" in request.headers.get("accept-encoding", ""):
        headers["Content-Encoding"] = "gzip"
        return FileResponse(gz, media_type=STL_TYPE, filename=r["name"], headers=headers)
    if not gz and path.exists():
        pack_stl_later(path)  # this request gets it unpacked, the next ones packed
    return FileResponse(path, media_type=STL_TYPE, filename=r["name"], headers=headers)


# Binary STL packs by 20-85 % (measured: organic models ~20-40 %, CAD parts 65-85 %), but gzip only manages
# ~40-60 MB/s per core. Packed on every request, a large model would come slower over the LAN than unpacked.
# So it is packed once in the background (after the upload, older files on their first request) and kept
# next to the model; requests then only read a file.
STL_TYPE = "model/stl"
STL_GZ_LEVEL = 6
STL_GZ_MIN_SAVING = 0.1  # below that, don't keep a second copy
_packing: set[Path] = set()


def stl_gz(model: Path) -> Path | None:
    """The packed copy of model, if it exists."""
    gz = model.with_name(model.name + ".gz")
    return gz if gz.is_file() else None


def _pack_stl(model: Path) -> Path | None:
    gz = model.with_name(model.name + ".gz")
    skip = model.with_name(model.name + ".nogz")  # packing didn't pay off: don't try again
    if gz.is_file() or skip.exists():
        return stl_gz(model)
    tmp = model.with_name(f"{model.name}.gz.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(model, "rb") as src, gzip.GzipFile(tmp, "wb", compresslevel=STL_GZ_LEVEL, mtime=0) as out:
            shutil.copyfileobj(src, out, 1024 * 1024)
        if tmp.stat().st_size > model.stat().st_size * (1 - STL_GZ_MIN_SAVING):
            skip.touch()
            return None
        tmp.replace(gz)
        return gz
    except OSError:  # file deleted meanwhile, disk full: then it stays unpacked
        return None
    finally:
        tmp.unlink(missing_ok=True)


def pack_stl_later(model: Path) -> None:
    """Pack model in a worker thread, once at a time per file. Needs a running event loop."""
    if model in _packing:
        return
    _packing.add(model)

    async def run():
        try:
            await asyncio.to_thread(_pack_stl, model)
        finally:
            _packing.discard(model)

    asyncio.get_running_loop().create_task(run())


@router.get("/files/{file_id}/plates/{plate}.png")
def get_plate_png(
    file_id: int, plate: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    r = _get_file(conn, file_id, user)
    png = files3d.plate_thumbnail(model_path(r), plate) if r["ext"] == ".3mf" else None
    if not png:
        raise HTTPException(404, {"code": "no_thumbnail"})
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/files/{file_id}/thumb.png")
def get_file_thumb(file_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Preview image for the library: first plate of the 3MF, otherwise the image of the last slice."""
    r = _get_file(conn, file_id, user)
    if r["ext"] == ".3mf":
        plates = json.loads(r["analysis"] or "{}").get("plates") or [{}]
        png = files3d.plate_thumbnail(model_path(r), plates[0].get("index") or 1)
        if png:
            return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})
    for (sid,) in conn.execute(
        "SELECT id FROM slices WHERE file_id = ? AND status = 'done' ORDER BY id DESC LIMIT 20", (file_id,)
    ):
        p = config.SLICES_DIR / str(sid) / "thumb.png"
        if p.exists():
            return FileResponse(p, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})
    raise HTTPException(404, {"code": "no_thumbnail"})


class FilePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    favorite: bool | None = None


@router.patch("/files/{file_id}")
def patch_file(
    file_id: int, body: FilePatch, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Rename (the extension stays, it determines how the file is read) and/or mark as favourite."""
    r = _get_file(conn, file_id, user)
    if body.name is not None:
        stem = Path(body.name.strip().replace("/", "-").replace("\\", "-")).name
        if stem.lower().endswith(r["ext"]):
            stem = stem[: -len(r["ext"])]
        stem = stem.strip()
        if not stem:
            raise HTTPException(400, {"code": "name_invalid"})
        name = stem[: 200 - len(r["ext"])] + r["ext"]
        conn.execute("UPDATE files SET name = ? WHERE id = ?", (name, file_id))
    if body.favorite is not None:
        conn.execute("UPDATE files SET favorite = ? WHERE id = ?", (int(body.favorite), file_id))
    return public_file(row(conn.execute("SELECT * FROM files WHERE id = ?", (file_id,))))


def _compact_settings(params: dict) -> dict:
    """What the history shows of a slice's settings (kept in the database, the slice folder may be gone)."""
    basic = params.get("basic") or {}
    profiles = params.get("profiles") or {}
    system = params.get("system_profiles") or {}
    proc = (profiles.get("process") or {}).get("name") if isinstance(profiles.get("process"), dict) else None
    return {
        "quality": basic.get("quality"),
        "supports": basic.get("supports"),
        "adhesion": basic.get("adhesion"),
        "strength": basic.get("strength"),
        "plate_type": params.get("plate_type"),
        "process": proc or system.get("process"),
        "advanced": len(params.get("advanced") or {}),
        "edited": bool(params.get("edit") or params.get("painted")),
    }


@router.get("/files/{file_id}/prints")
def file_prints(file_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Every print of a model, newest first: as in the history (printer, time, grams, cost, result, image)
    plus the settings it was sliced with and whether the same G-code can go out again."""
    r = _get_file(conn, file_id, user)
    items = stats._collect(conn, " AND s.file_id = ?", [r["id"]], 200)
    sids = list({it["slice_id"] for it in items})
    slices = (
        {
            s["id"]: s
            for s in rows(
                conn.execute(
                    f"SELECT id, status, params, result FROM slices WHERE id IN ({','.join('?' * len(sids))})", sids
                )
            )
        }
        if sids
        else {}
    )
    for it in items:
        s = slices.get(it["slice_id"]) or {}
        params = json.loads(s.get("params") or "{}")
        result = json.loads(s.get("result") or "{}")
        out = config.SLICES_DIR / str(it["slice_id"]) / (result.get("output") or "")
        it["settings"] = _compact_settings(params)
        it["slice_ready"] = bool(s.get("status") == "done" and result.get("output") and out.is_file())
    return {"items": items, "currency": get_app_settings(conn).get("currency") or "EUR"}


@router.delete("/files/{file_id}")
def delete_file(file_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Delete from the library: model and slice folders go, the history (jobs) stays.
    Not while a job with it is waiting, being sent or printing."""
    r = _get_file(conn, file_id, user)
    busy = conn.execute(
        "SELECT 1 FROM jobs j JOIN slices s ON s.id = j.slice_id WHERE s.file_id = ? "
        "AND j.status IN ('queued', 'sending', 'printing', 'uploaded') LIMIT 1",
        (file_id,),
    ).fetchone()
    if busy:
        raise HTTPException(409, {"code": "file_in_use"})
    sids = [x[0] for x in conn.execute("SELECT id FROM slices WHERE file_id = ?", (file_id,))]
    with transaction(conn):
        conn.execute("UPDATE files SET deleted_at = ? WHERE id = ?", (_now(), r["id"]))
        conn.execute(
            "UPDATE slices SET status = 'cancelled', finished_at = ? "
            "WHERE file_id = ? AND status IN ('queued', 'slicing', 'device')",
            (_now(), file_id),
        )
    for sid in sids:
        t = _slice_tasks.pop(sid, None)
        if t:
            t.cancel()
        shutil.rmtree(config.SLICES_DIR / str(sid), ignore_errors=True)
    shutil.rmtree(file_dir(r["id"]), ignore_errors=True)
    return {"ok": True}


@router.get("/files/{file_id}/scene")
def get_scene(
    file_id: int, plate: int = 1, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Objects of a plate with their placement (for editing in 3D). STL/OBJ: one mesh without placement."""
    r = _get_file(conn, file_id, user)
    if r["ext"] != ".3mf":
        return {
            "bed": None,
            "origin": [0, 0],
            "plates": 1,
            "items": [{"index": 0, "m": None, "name": ""}],
            "item_count": 1,
        }
    try:
        return scene.plate_scene(model_path(r), plate)
    except (KeyError, zipfile.BadZipFile, ValueError):
        raise HTTPException(400, {"code": "file_broken"}) from None


# --- Slicen -----------------------------------------------------------------------------


class ThenIn(BaseModel):
    """What happens after slicing ("Print" in one step): the server starts the job itself."""

    action: Literal["print", "queue", "upload"] = "print"
    plate_confirmed: bool = False
    options: dict = Field(default_factory=dict)


class SliceIn(BaseModel):
    file_id: int
    printer_id: int
    plate: int = Field(default=1, ge=1, le=200)
    use_creator: bool = False
    basic: dict = Field(default_factory=dict)
    advanced: dict = Field(default_factory=dict)  # Orca values (catalog.ADVANCED), only what changed
    plate_type: str | None = None
    mapping: list[int] = Field(default_factory=list)  # tool/slot per filament of the model
    thumbnail: str | None = None  # data:image/png;base64,…
    edit: list[dict] | None = None  # edit in 3D (engine/scene.py)
    extra_plates: list[int] = Field(default_factory=list, max_length=50)  # further plates from the same run
    # many copies: one edit of its own per further plate (only with edit), identical ones are sliced once
    extra_edits: list[list[dict]] = Field(default_factory=list, max_length=50)
    paint: list[dict] | None = None  # painting (engine/scene.py clean_paint); STL/OBJ only with edit
    parts: dict | None = None  # parts and height ranges per source (scene.clean_parts), only with edit
    mixes: list[dict] = Field(default_factory=list, max_length=8)  # Mischfarben [{a, b, ratio}] (scene.clean_mixes)
    base_filament: str | int | None = None  # whole model in filament n or mix "m1" …, only with edit
    device: bool = False  # slice on the user's device (app, engine/device.py)
    process_profile: int | None = None  # own process profile (userprofiles) instead of the quality
    filament_profiles: list[int | None] = Field(default_factory=list, max_length=32)  # per filament, None = matching
    # Orca's own profiles picked by name (GET /printers/{id}/system-profiles); own profiles above win
    process_name: str | None = Field(default=None, max_length=300)
    filament_names: list[str | None] = Field(default_factory=list, max_length=32)
    then: ThenIn | None = None  # start a job right after slicing (Print in one step)


def public_slice(r: dict) -> dict:
    return {
        "id": r["id"],
        "file_id": r["file_id"],
        "printer_id": r["printer_id"],
        "model": r["model"],
        "params": json.loads(r["params"] or "{}"),
        "status": r["status"],
        "result": json.loads(r["result"] or "{}"),
        "error": r["error"],
        "created_at": r["created_at"],
        "finished_at": r["finished_at"],
    }


def _decode_png(data: str | None) -> bytes | None:
    if not data:
        return None
    if "," in data:
        data = data.split(",", 1)[1]
    try:
        png = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return None
    return png if png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) < 2_000_000 else None


def filament_colors(tools: list[dict], mapping: list[int], wanted: list[dict]) -> list[str]:
    """Colour per model filament: that of the spool in the mapped tool/slot, otherwise the one from the file."""
    by_index = {t["index"]: t for t in tools}
    out = []
    for i, w in enumerate(wanted):
        t = by_index.get(mapping[i]) if i < len(mapping) else None
        out.append(((t or {}).get("color") or w.get("color") or "")[:7])
    return out


def filament_profiles(model_id: str, tools: list[dict], mapping: list[int], wanted: list[dict]) -> list[str]:
    """Filament profile per model filament from what is loaded in the mapped tool/slot."""
    lib = slicer.library()
    by_index = {t["index"]: t for t in tools}
    out = []
    allowed = None
    for i, want in enumerate(wanted or [{}]):
        t = by_index.get(mapping[i]) if i < len(mapping) else None
        named = ((t or {}).get("profile") or {}).get("name") if not ((t or {}).get("profile") or {}).get("id") else None
        if named:  # Orca profile set by hand for this slot (printers/slots.py)
            if allowed is None:
                allowed = {x["name"] for x in catalog.system_filaments(lib, catalog.model(model_id))}
            if named in allowed:
                out.append(named)
                continue
        material = (t or {}).get("type") or want.get("type") or "PLA"
        try:
            out.append(
                catalog.pick_filament(
                    lib,
                    model_id,
                    material,
                    (t or {}).get("sub_type"),
                    (t or {}).get("vendor"),
                    (t or {}).get("bambu_id"),
                )
            )
        except KeyError:
            out.append(catalog.pick_filament(lib, model_id, "PLA"))
    return out


@router.get("/advanced")
def advanced_fields(
    printer_id: int,
    quality: str = "standard",
    plate_type: str | None = None,
    tool: int = 0,
    supports: str = "off",
    adhesion: str = "auto",
    strength: str = "normal",
    finish: str | None = None,
    process_profile: int | None = None,
    filament_profile: int | None = None,
    process_name: str | None = None,
    filament_name: str | None = None,
    user: dict = Depends(current_user),
    conn: sqlite3.Connection = Depends(get_db),
):
    """Advanced fields with the values that apply without changes (process profile with the basic settings
    + filament in the tool)."""
    prow = load_row(conn, printer_id)
    if not prow:
        raise HTTPException(404, {"code": "printer_not_found"})
    m = catalog.model(prow["model"])
    if quality not in m["quality"]:
        quality = "standard"
    plate_type = plate_type if plate_type in m["plates"] else (prow["settings"].get("plate") or m["default_plate"])
    lib = slicer.library()
    a = manager.adapters.get(printer_id)
    tools = a.state.get("tools", []) if a else []
    try:
        if process_profile:
            process = userprofiles.resolve(conn, process_profile, "process", prow["model"])[0]
        elif process_name and process_name in {p["name"] for p in catalog.system_processes(lib, m)}:
            process = lib.flat("process", process_name, m["vendor"])
        else:
            process = lib.flat("process", m["quality"][quality], m["vendor"])
        basic = catalog.clean_basic(
            {"supports": supports, "adhesion": adhesion, "strength": strength, "finish": finish}
        )
        process.update(catalog.basic_overrides(basic, plate_type))
        if filament_profile:
            filament, info = userprofiles.resolve(conn, filament_profile, "filament", prow["model"])
            name = info["name"]
        elif filament_name and filament_name in {x["name"] for x in catalog.system_filaments(lib, m)}:
            name = filament_name
            filament = lib.flat("filament", name)
        elif own := ((next((t for t in tools if t["index"] == tool), None) or {}).get("profile") or {}).get("id"):
            filament, info = userprofiles.resolve(conn, own, "filament", prow["model"])
            name = info["name"]
        else:
            name = filament_profiles(prow["model"], tools, [tool], [{}])[0]
            filament = lib.flat("filament", name)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 – profiles missing (e.g. engine not installed)
        raise HTTPException(503, {"code": "profile_missing", "detail": str(e)}) from None
    return {
        "fields": catalog.ADVANCED,
        "defaults": catalog.advanced_defaults(process, filament, plate_type),
        "filament": name,
    }


@router.post("/slices")
async def create_slice(body: SliceIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return await start_slice(conn, user, body)


@dataclasses.dataclass
class _PreparedSlice:
    sid: int
    job: slicer.SliceJob
    extras: list[tuple[int, int]]
    more_jobs: list[tuple[int, slicer.SliceJob]]
    group: list[dict]
    replaced: list[int]  # older slices of the file marked cancelled: stop their tasks
    printer_id: int
    printer_settings: dict | None  # changed settings of the printer (build plate) for the manager


async def start_slice(conn, user: dict, body: SliceIn, order_id: int | None = None) -> dict:
    """Check the request, store the slice (and its further plates) and start slicing in the background.
    order_id: slice for an order of the queue across printers (orders.py): it replaces no other slice of the
    file, and a slice the user starts on the print page doesn't replace it either.

    The checks read the 3MF (zip/XML) and write to SQLite: that runs in a worker thread, so a large file or slow
    storage doesn't hold up the event loop (printer status, camera, other requests)."""
    a = manager.adapters.get(body.printer_id)
    state = dict(a.state) if a else None
    tools = list(state.get("tools") or []) if state else []
    p = await asyncio.to_thread(_prepare_slice, conn, user, body, order_id, tools, state)
    if p.printer_settings is not None:
        manager.update_settings(p.printer_id, p.printer_settings)
    for o in p.replaced:
        t = _slice_tasks.pop(o, None)
        if t:
            t.cancel()
    out = public_slice(row(conn.execute("SELECT * FROM slices WHERE id = ?", (p.sid,))))
    # a request for the same file that was checked at the same time may have replaced this one meanwhile
    if out["status"] != "cancelled":
        _slice_tasks[p.sid] = asyncio.create_task(_run_slice(p.sid, p.job, p.extras, p.more_jobs, body.device))
    out["group"] = p.group
    return out


def _prepare_slice(
    conn, user: dict, body: SliceIn, order_id: int | None, tools: list[dict], state: dict | None
) -> _PreparedSlice:
    """The synchronous part of start_slice (worker thread): check, store, build the slicer job.
    tools/state: snapshot of the printer's live state, taken in the event loop."""
    f = _get_file(conn, body.file_id, user)
    prow = load_row(conn, body.printer_id)
    if not prow:
        raise HTTPException(404, {"code": "printer_not_found"})
    test = None
    if f.get("kind") == "calibration":
        # calibration plate (calibration.py): its slot, its settings, nothing else
        from . import calibration

        test = calibration.for_slice(conn, f, prow["id"])
        body = body.model_copy(
            update={
                "mapping": [test["tool"]],
                "edit": None,
                "extra_edits": [],
                "paint": None,
                "parts": None,
                "mixes": [],
                "base_filament": None,
                "extra_plates": [],
                "use_creator": False,
                "filament_profiles": [],
                "filament_names": [],
            }
        )
    model_id = prow["model"]
    m = catalog.model(model_id)
    analysis = json.loads(f["analysis"] or "{}")
    use_creator = body.use_creator and f["ext"] == ".3mf" and analysis.get("creator_settings")
    plate_type = body.plate_type or prow["settings"].get("plate") or m["default_plate"]
    if plate_type not in m["plates"]:
        raise HTTPException(400, {"code": "plate_unknown"})
    basic = catalog.clean_basic(body.basic)
    advanced = catalog.clean_advanced(body.advanced)
    try:
        n_src = len(scene.project_items(model_path(f))) if f["ext"] == ".3mf" and body.edit else 1
        edit = scene.clean_edit(body.edit, n_src)
        extra_edits = [scene.clean_edit(e, n_src) for e in body.extra_edits] if edit else []
        paint = scene.clean_paint(body.paint)
        parts = scene.clean_parts(body.parts, n_src) if body.parts else None
        if parts and not edit:
            raise scene.EditError("parts_invalid")
        # STL/OBJ are only written as 3MF with edit (key "mesh"); 3MF projects name their meshes
        if paint and (("mesh" in paint) != (f["ext"] != ".3mf") or (f["ext"] != ".3mf" and not edit)):
            raise scene.EditError("paint_invalid")
    except scene.EditError as e:
        raise HTTPException(400, {"code": str(e)}) from None
    except (KeyError, zipfile.BadZipFile):
        raise HTTPException(400, {"code": "file_broken"}) from None
    wanted = list(analysis.get("filaments") or [{}])
    # painted colours beyond the file's: more filaments (assignment from mapping)
    while len(wanted) < max(scene.paint_colors(paint), scene.parts_extruders(parts)):
        wanted.append({})
    # mixed colours: Orca counts them after the real filaments (filament len(wanted) + k)
    try:
        mix_defs = scene.clean_mixes(body.mixes, len(wanted))
        n_mix = len(body.mixes) if mix_defs else 0
        scene.resolve_mixes(parts, len(wanted), n_mix)
        base_ext = None
        if body.base_filament not in (None, "", 1, "1"):
            v = str(body.base_filament)
            if re.fullmatch(r"m[1-8]", v) and int(v[1:]) <= n_mix:
                base_ext = len(wanted) + int(v[1:])
            elif v.isdigit() and 1 <= int(v) <= len(wanted):
                base_ext = int(v)
            else:
                raise scene.EditError("mix_unknown")
            if not edit:
                raise scene.EditError("edit_invalid")
    except scene.EditError as e:
        raise HTTPException(400, {"code": str(e)}) from None
    mapping = list(body.mapping[: len(wanted)])
    while len(mapping) < len(wanted):
        mapping.append(mapping[-1] if mapping else 0)
    try:
        filaments = filament_profiles(model_id, tools, mapping, wanted)
    except KeyError as e:
        raise HTTPException(400, {"code": "profile_missing", "detail": str(e)}) from None
    # Orca profiles the user picked (only ones that fit the printer)
    sys_info = {}
    process_name = None
    if body.process_name and not body.process_profile:
        if body.process_name not in {p["name"] for p in catalog.system_processes(slicer.library(), m)}:
            raise HTTPException(400, {"code": "profile_unknown"})
        process_name = sys_info["process"] = body.process_name
    if any(body.filament_names):
        allowed = {x["name"] for x in catalog.system_filaments(slicer.library(), m)}
        for i, name in enumerate(body.filament_names[: len(filaments)]):
            if name:
                if name not in allowed:
                    raise HTTPException(400, {"code": "profile_unknown"})
                filaments[i] = name
                sys_info.setdefault("filaments", {})[str(i)] = name
    # resolve own profiles for this printer
    own_process, own_fils, own_info = None, [], {}
    if body.process_profile:
        own_process, info = userprofiles.resolve(conn, body.process_profile, "process", model_id)
        own_info["process"] = info
    by_index = {t["index"]: t for t in tools}
    for i in range(len(wanted)):
        pid = body.filament_profiles[i] if i < len(body.filament_profiles) else None
        if not pid and not (i < len(body.filament_names) and body.filament_names[i]):
            pid = ((by_index.get(mapping[i]) or {}).get("profile") or {}).get("id")  # own profile set for the slot
        if pid:
            flat, info = userprofiles.resolve(conn, pid, "filament", model_id)
            own_fils.append(flat)
            own_info.setdefault("filaments", {})[str(i)] = info
        else:
            own_fils.append(None)
    params = {
        "plate": body.plate,
        "use_creator": bool(use_creator),
        "basic": basic,
        "plate_type": plate_type,
        "mapping": mapping,
        "filaments": filaments,
    }
    if own_info:
        params["profiles"] = own_info
    if sys_info:
        params["system_profiles"] = sys_info
    if body.device:
        params["device"] = True
    if advanced:
        params["advanced"] = advanced
    if edit:
        params["edit"] = edit
    if paint:
        params["painted"] = scene.paint_layers(paint)
    if mix_defs:
        params["mixes"] = body.mixes
    if base_ext:
        params["base_filament"] = str(body.base_filament)
    if test:
        params["calibration"] = test["id"]
    if order_id:
        params["order"] = order_id
    if parts:
        params["parts"] = {
            str(k): {"parts": [{"kind": p["kind"], "name": p["name"]} for p in v["parts"]], "ranges": len(v["ranges"])}
            for k, v in parts.items()
        }
    # remember the build plate per printer
    printer_settings = None
    if prow["settings"].get("plate") != plate_type:
        prow["settings"]["plate"] = plate_type
        conn.execute("UPDATE printers SET settings = ? WHERE id = ?", (json.dumps(prow["settings"]), prow["id"]))
        printer_settings = prow["settings"]
    with transaction(conn):
        # replace older, still running jobs of the same file
        old = (
            []
            if order_id
            else [
                r["id"]
                for r in conn.execute(
                    "SELECT id FROM slices WHERE file_id = ? AND user_id = ? AND status IN ('queued', 'slicing', 'device') "
                    "AND json_extract(params, '$.order') IS NULL",
                    (f["id"], user["id"]),
                )
            ]
        )
        for sid in old:
            conn.execute("UPDATE slices SET status = 'cancelled', finished_at = ? WHERE id = ?", (_now(), sid))
        cur = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, params) VALUES (?,?,?,?,?)",
            (f["id"], user["id"], prow["id"], model_id, json.dumps(params)),
        )
        sid = cur.lastrowid
        if test:
            calibration.slice_started(conn, test["id"], sid)
        # further plates: entries of their own, sliced in the same Orca run
        extras: list[tuple[int, int]] = []
        if f["ext"] == ".3mf" and not edit:
            known = {p.get("index") for p in analysis.get("plates") or []}
            for p in dict.fromkeys(body.extra_plates):
                if p != body.plate and p in known:
                    c2 = conn.execute(
                        "INSERT INTO slices(file_id, user_id, printer_id, model, params) VALUES (?,?,?,?,?)",
                        (f["id"], user["id"], prow["id"], model_id, json.dumps({**params, "plate": p, "group": sid})),
                    )
                    extras.append((c2.lastrowid, p))
        # many copies: further plates with their own edit, one Orca run per distinct arrangement
        more: list[tuple[int, list]] = []
        copies: list[tuple[int, int]] = [(sid, 1)]
        seen = {json.dumps(edit): sid}
        for k, e in enumerate(extra_edits, start=2):
            key = json.dumps(e)
            if key not in seen:
                c3 = conn.execute(
                    "INSERT INTO slices(file_id, user_id, printer_id, model, params) VALUES (?,?,?,?,?)",
                    (f["id"], user["id"], prow["id"], model_id, json.dumps({**params, "edit": e, "group": sid})),
                )
                seen[key] = c3.lastrowid
                more.append((c3.lastrowid, e))
            copies.append((seen[key], k))
    job = slicer.SliceJob(
        source=model_path(f),
        source_name=f["name"],
        model_id=model_id,
        workdir=config.SLICES_DIR / str(sid),
        plate=body.plate,
        basic=basic,
        advanced=advanced,
        plate_type=plate_type,
        filaments=filaments,
        use_creator=bool(use_creator),
        creator_foreign=bool(use_creator) and not catalog.same_printer(model_id, analysis.get("creator_printer")),
        thumbnail=_decode_png(body.thumbnail),
        edit=edit,
        paint=paint,
        parts=parts,
        mixes=mix_defs,
        base_extruder=base_ext,
        colors=filament_colors(tools, mapping, wanted),
        process_profile=own_process,
        filament_data=own_fils,
        process_name=process_name,
        nozzle_type=nozzle.effective_type(prow["settings"], state),
        calib=test["calib"] if test else None,
    )
    if edit:
        job.plate = 1  # edited projects only have one plate left
    more_jobs = [(i, dataclasses.replace(job, workdir=config.SLICES_DIR / str(i), edit=e)) for i, e in more]
    if len(copies) > 1:
        group = [{"id": i, "plate": p} for i, p in copies]
    else:
        group = [{"id": sid, "plate": body.plate}] + [{"id": i, "plate": p} for i, p in extras]
    if body.then:
        params["then"] = {
            "action": body.then.action,
            "options": _clean_options(body.then.options),
            "plate_confirmed": body.then.plate_confirmed,
            "group": [g["id"] for g in group],
            "state": "waiting",
        }
        conn.execute("UPDATE slices SET params = ? WHERE id = ?", (json.dumps(params), sid))
    return _PreparedSlice(sid, job, extras, more_jobs, group, old, prow["id"], printer_settings)


async def _set_slice(sid: int, **values) -> dict | None:
    conn = db.connect()
    try:
        cols = ", ".join(f"{k} = ?" for k in values)
        conn.execute(f"UPDATE slices SET {cols} WHERE id = ? AND status != 'cancelled'", (*values.values(), sid))
        r = row(conn.execute("SELECT * FROM slices WHERE id = ?", (sid,)))
    finally:
        conn.close()
    if r:
        await hub.broadcast({"type": "slice", "slice": public_slice(r)})
    return r


async def _run_slice(
    sid: int,
    job: slicer.SliceJob,
    extras: list[tuple[int, int]] | None = None,
    more: list[tuple[int, slicer.SliceJob]] | None = None,
    on_device: bool = False,
) -> None:
    """extras: further plates from the same run; more: further plates with their own edit (own run).
    on_device: Orca runs on the user's device (engine/device.py), the server prepares and evaluates.
    Each result gets `duration`: seconds from the start of this job to the finished result (waiting for a free
    slicer and, on the device, fetching and sending back included). Further plates taken from the same run without
    slicing again get `cached` instead."""
    t0 = time.monotonic()
    took = lambda: round(time.monotonic() - t0, 1)  # noqa: E731
    extras = extras or []
    runner = device.runner(_set_slice) if on_device else None
    more = more or []
    others = [e for e, _ in extras] + [m for m, _ in more]
    try:

        async def on_state(s):
            for i in [sid, *(e for e, _ in extras)]:
                await _set_slice(i, status=s)

        res = await slicer.run(job, on_state, runner)
        if job.calib:  # calibration test: its commands per layer into the G-code
            from . import calibration

            await asyncio.to_thread(calibration.postprocess, job, res)
        res["duration"] = took()
        await _set_slice(sid, status="done", result=json.dumps(res), finished_at=_now())
        for eid, plate in extras:
            try:
                r2 = await asyncio.to_thread(slicer.collect_other, job, plate, config.SLICES_DIR / str(eid))
                r2["cached"] = True
                await _set_slice(eid, status="done", result=json.dumps(r2), finished_at=_now())
            except slicer.SliceError as e:
                await _set_slice(
                    eid,
                    status="failed",
                    error=json.dumps({"code": e.code, "detail": e.detail[:500]}),
                    finished_at=_now(),
                )
        for mid, mjob in more:
            try:

                async def on_more(s, mid=mid):
                    await _set_slice(mid, status=s)

                r3 = await slicer.run(mjob, on_more, runner)
                r3["duration"] = took()
                await _set_slice(mid, status="done", result=json.dumps(r3), finished_at=_now())
            except slicer.SliceError as e:
                log.warning("Slice %s: %s %s", mid, e.code, e.detail)
                await _set_slice(
                    mid,
                    status="failed",
                    error=json.dumps({"code": e.code, "detail": e.detail[:500]}),
                    finished_at=_now(),
                )
        try:
            await run_then(sid)
        except Exception:  # noqa: BLE001
            log.exception("Slice %s: start after slicing", sid)
    except asyncio.CancelledError:
        shutil.rmtree(job.workdir, ignore_errors=True)
        for _, mjob in more:
            shutil.rmtree(mjob.workdir, ignore_errors=True)
        raise
    except slicer.SliceError as e:
        log.warning("Slice %s: %s %s", sid, e.code, e.detail)
        for i in [sid, *others]:
            await _set_slice(
                i, status="failed", error=json.dumps({"code": e.code, "detail": e.detail[:500]}), finished_at=_now()
            )
    except Exception as e:  # noqa: BLE001
        log.exception("Slice %s", sid)
        for i in [sid, *others]:
            await _set_slice(
                i,
                status="failed",
                error=json.dumps({"code": "slice_failed", "detail": str(e)[:500]}),
                finished_at=_now(),
            )
    finally:
        _slice_tasks.pop(sid, None)


def _get_slice(conn, sid: int, user: dict) -> dict:
    r = row(conn.execute("SELECT * FROM slices WHERE id = ?", (sid,)))
    if not r or (r["user_id"] != user["id"] and user["role"] != "admin"):
        raise HTTPException(404, {"code": "slice_not_found"})
    return r


@router.get("/slices/{sid}")
def get_slice(sid: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return public_slice(_get_slice(conn, sid, user))


@router.post("/slices/{sid}/cancel")
async def cancel_slice(sid: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Stop slicing (with its further plates) and drop a start that was asked for afterwards."""
    s = _get_slice(conn, sid, user)
    params = json.loads(s["params"] or "{}")
    if (params.get("then") or {}).get("state") == "waiting":
        params["then"]["state"] = "cancelled"
        await _set_slice(sid, params=json.dumps(params))
    if s["status"] in ("queued", "slicing", "device"):
        ids = [sid] + [
            r["id"]
            for r in rows(conn.execute("SELECT id FROM slices WHERE json_extract(params, '$.group') = ?", (sid,)))
        ]
        for i in ids:
            await _set_slice(i, status="cancelled", finished_at=_now())
        t = _slice_tasks.pop(sid, None)
        if t:
            t.cancel()
    return public_slice(row(conn.execute("SELECT * FROM slices WHERE id = ?", (sid,))))


# --- Slicing on the device (engine/device.py) ---


def _device_slice(conn, sid: int, user: dict) -> Path:
    r = _get_slice(conn, sid, user)
    w = config.SLICES_DIR / str(r["id"])
    if r["status"] != "device" or not device.waiting(w):
        raise HTTPException(409, {"code": "device_not_waiting"})
    return w


@router.get("/slices/{sid}/device-job")
def device_job(sid: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    w = _device_slice(conn, sid, user)
    return Response(device.job_zip(w), media_type="application/zip")


@router.post("/slices/{sid}/device-result")
async def device_result(
    sid: int, request: Request, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    w = _device_slice(conn, sid, user)
    data = await request.body()
    if len(data) > device.MAX_ZIP:
        raise HTTPException(413, {"code": "device_zip_too_big"})
    await device.accept_async(w, data)
    return {"ok": True}


class DeviceFailIn(BaseModel):
    code: str = "device_failed"
    detail: str = ""


@router.post("/slices/{sid}/device-fail")
def device_fail(
    sid: int, body: DeviceFailIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    w = _device_slice(conn, sid, user)
    device.fail(w, body.code, body.detail)
    return {"ok": True}


@router.get("/slices/{sid}/thumbnail.png")
def slice_thumbnail(sid: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    _get_slice(conn, sid, user)
    p = config.SLICES_DIR / str(sid) / "thumb.png"
    if not p.exists():
        raise HTTPException(404, {"code": "no_thumbnail"})
    return FileResponse(p, media_type="image/png")


def _gcode_from_3mf(res3mf: Path, plate: int, dest: Path) -> bool:
    """Get the plate's G-code from the result. Orca also stores it separately, but not when it was sliced
    on the device (engine/device.py only sends the result back)."""
    try:
        with zipfile.ZipFile(res3mf) as z:
            name = f"Metadata/plate_{plate}.gcode"
            if name not in z.namelist():
                return False
            tmp = dest.with_suffix(".tmp")
            with z.open(name) as src, open(tmp, "wb") as out:
                shutil.copyfileobj(src, out)
            tmp.replace(dest)
            return True
    except (OSError, zipfile.BadZipFile):
        return False


@router.get("/slices/{sid}/layers.bin")
async def slice_layers(
    sid: int, request: Request, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Layer preview (format see engine/layers.py), gzip, cached in the slice folder."""
    r = _get_slice(conn, sid, user)
    if r["status"] != "done":
        raise HTTPException(409, {"code": "slice_not_ready"})
    result = json.loads(r["result"] or "{}")
    w = config.SLICES_DIR / str(sid)
    plate = int(result.get("plate") or 1)
    gcode = w / f"plate_{plate}.gcode"
    if not gcode.exists() and not await asyncio.to_thread(_gcode_from_3mf, w / "result.gcode.3mf", plate, gcode):
        raise HTTPException(404, {"code": "no_layers"})
    headers = {"Cache-Control": "private, max-age=3600"}
    if "gzip" in request.headers.get("accept-encoding", ""):
        gz = await asyncio.to_thread(_layers_gz, gcode, w)
        headers["Content-Encoding"] = "gzip"
        return FileResponse(gz, media_type="application/octet-stream", headers=headers)
    data = await asyncio.to_thread(layers.cached, gcode, w / "layers.bin")
    return Response(data, media_type="application/octet-stream", headers=headers)


def _layers_gz(gcode: Path, w: Path) -> Path:
    """layers.bin packed once and kept next to it (older slices get it on the first request), so a request
    only reads a file instead of packing several MB again."""
    gz = w / "layers.bin.gz"
    try:
        if gz.stat().st_mtime >= gcode.stat().st_mtime:
            with gzip.open(gz, "rb") as f:
                if f.read(4) == layers.MAGIC:  # older format: pack again
                    return gz
    except (OSError, EOFError):
        pass
    data = layers.cached(gcode, w / "layers.bin")
    # own temporary name per call: two requests at once must not write into the same file
    tmp = w / f"layers.bin.gz.{os.getpid()}.{threading.get_ident()}.tmp"
    tmp.write_bytes(gzip.compress(data, 5))
    tmp.replace(gz)
    return gz


# --- Print jobs ----------------------------------------------------------------------
# --- Print jobs ----------------------------------------------------------------------


class JobIn(BaseModel):
    slice_id: int
    action: Literal["print", "queue", "upload"] = "print"
    plate_confirmed: bool = False
    options: dict = Field(default_factory=dict)


ACTIVE = ("queued", "sending", "printing", "uploaded")


def public_job(r: dict) -> dict:
    return {
        "id": r["id"],
        "slice_id": r["slice_id"],
        "printer_id": r["printer_id"],
        "user_id": r["user_id"],
        "name": r["name"],
        "status": r["status"],
        "mapping": json.loads(r["mapping"] or "[]"),
        "options": json.loads(r["options"] or "{}"),
        "remote_file": r["remote_file"],
        "error": json.loads(r["error"]) if r["error"] else None,
        "position": r["position"],
        "created_at": r["created_at"],
        "started_at": r["started_at"],
        "finished_at": r["finished_at"],
    }


def _job_mapping(slice_row: dict) -> list[int]:
    params = json.loads(slice_row["params"] or "{}")
    result = json.loads(slice_row["result"] or "{}")
    used = set(result.get("used_filaments") or range(len(params.get("mapping") or [0])))
    return [t if i in used else -1 for i, t in enumerate(params.get("mapping") or [0])]


def _clean_options(o: dict) -> dict:
    out = {k: bool(o[k]) for k in ("bed_level", "flow_cali", "timelapse", "first_layer") if k in o}
    if isinstance(o.get("skip"), list) and o["skip"]:
        out["skip"] = [str(x) for x in o["skip"]][:200]  # objects to skip (engine/objects.py ids)
    return out


async def _broadcast_job(job_id: int) -> None:
    conn = db.connect()
    try:
        r = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
    finally:
        conn.close()
    if r:
        await hub.broadcast({"type": "job", "job": public_job(r)})


def _set_job(conn, job_id: int, **values) -> None:
    cols = ", ".join(f"{k} = ?" for k in values)
    conn.execute(f"UPDATE jobs SET {cols} WHERE id = ?", (*values.values(), job_id))


async def _mark_plate_clear(printer_id: int) -> None:
    a = manager.adapters.get(printer_id)
    if not a:
        return
    conn = db.connect()
    try:
        prow = load_row(conn, printer_id)
        prow["settings"]["cleared"] = a.state.get("job_file")
        conn.execute("UPDATE printers SET settings = ? WHERE id = ?", (json.dumps(prow["settings"]), printer_id))
    finally:
        conn.close()
    manager.update_settings(printer_id, prow["settings"])


def _ensure_can_start(printer_id: int, mapping: list[int], plate_confirmed: bool) -> None:
    a = manager.adapters.get(printer_id)
    if not a:
        raise HTTPException(404, {"code": "printer_not_found"})
    pub = manager.public(printer_id)
    if not plate_confirmed and not pub["plate_clear"]:
        raise HTTPException(409, {"code": "plate_not_clear"})
    try:
        a.check_ready([m for m in mapping if m >= 0])
        a.check_mapping(mapping)
    except PrinterError as e:
        raise HTTPException(409, {"code": e.code, "detail": e.detail, **e.extra}) from None


@router.post("/jobs")
async def create_job(body: JobIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    s = _get_slice(conn, body.slice_id, user)
    return await _new_job(conn, s, user["id"], body.action, body.options, body.plate_confirmed)


async def _new_job(
    conn, s: dict, user_id: int, action: str, options: dict, plate_confirmed: bool, mapping: list[int] | None = None
) -> dict:
    """Job for a finished slice: print now, queue or only upload. HTTPException if it can't start."""
    if s["status"] != "done":
        raise HTTPException(409, {"code": "slice_not_ready"})
    printer_id = s["printer_id"]
    if not printer_id or printer_id not in manager.adapters:
        raise HTTPException(404, {"code": "printer_not_found"})
    f = row(conn.execute("SELECT name FROM files WHERE id = ?", (s["file_id"],)))
    mapping = mapping if mapping is not None else _job_mapping(s)
    options = _clean_options(options)
    if action == "print":
        _ensure_can_start(printer_id, mapping, plate_confirmed)
        if plate_confirmed:
            await _mark_plate_clear(printer_id)
    status = {"print": "sending", "queue": "queued", "upload": "sending"}[action]
    with transaction(conn):
        pos = conn.execute(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM jobs WHERE printer_id = ?", (printer_id,)
        ).fetchone()[0]
        cur = conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, mapping, options, position) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                s["id"],
                printer_id,
                user_id,
                Path(f["name"]).stem if f else "Druck",
                status,
                json.dumps(mapping),
                json.dumps(options),
                pos,
            ),
        )
        jid = cur.lastrowid
    if action in ("print", "upload"):
        _job_tasks[jid] = asyncio.create_task(_send(jid, start=action == "print"))
    await _broadcast_job(jid)
    return public_job(row(conn.execute("SELECT * FROM jobs WHERE id = ?", (jid,))))


def _hold_reason(s: dict) -> str | None:
    """Reasons not to start on its own after slicing: the user should look first.
    A spool that may run out is no reason: that is only a warning (see _short_spools)."""
    result = json.loads(s["result"] or "{}")
    if any(w.get("code") == "nozzle_too_soft" for w in result.get("warnings") or []):
        return "nozzle_too_soft"
    return None


async def _short_spools(conn, s: dict) -> list[dict]:
    """Spools that may run out according to Spoolman (for the warning after starting)."""
    try:
        return (await stats.estimate(conn, s))["short"]
    except Exception:  # noqa: BLE001
        log.exception("Slice %s: cost", s["id"])
        return []


async def run_then(sid: int) -> None:
    """Print in one step: after slicing start (or queue/upload) what the user asked for.
    Further plates go into the queue one after another. Anything in the way → held, with a reason."""
    conn = db.connect()
    try:
        s = row(conn.execute("SELECT * FROM slices WHERE id = ?", (sid,)))
        params = json.loads(s["params"] or "{}") if s else {}
        then = params.get("then")
        if not then or then.get("state") != "waiting" or s["status"] != "done":
            return
        group = [row(conn.execute("SELECT * FROM slices WHERE id = ?", (i,))) for i in then.get("group") or [sid]]
        state, reason, jobs, short = "started", None, [], []
        if any(not g or g["status"] != "done" for g in group):
            state, reason = "held", "slice_failed"
        else:
            reason = _hold_reason(s)
            if reason:
                state = "held"
            elif then["action"] != "upload":
                short = await _short_spools(conn, s)
        if state == "started":
            try:
                j = await _new_job(
                    conn,
                    group[0],
                    s["user_id"],
                    then["action"],
                    then.get("options") or {},
                    bool(then.get("plate_confirmed")),
                )
                jobs.append(j["id"])
                rest = "upload" if then["action"] == "upload" else "queue"
                for g in group[1:]:
                    jobs.append((await _new_job(conn, g, s["user_id"], rest, then.get("options") or {}, False))["id"])
            except HTTPException as e:
                state = "held"
                reason = (e.detail or {}).get("code", "send_failed") if isinstance(e.detail, dict) else "send_failed"
        params["then"] = {**then, "state": state, "reason": reason, "jobs": jobs, "short": short}
        file_id = s["file_id"]
        user_id = s["user_id"]
    finally:
        conn.close()
    await _set_slice(sid, params=json.dumps(params))
    if state == "held":
        await push.notify(
            "problem",
            "Druck nicht gestartet",
            "Das Slicen ist fertig, der Druck wartet auf dich.",
            f"#/print/{file_id}",
            f"slice-{sid}",
            user_id=user_id,
        )
    elif short:
        await push.notify(
            "problem",
            "Spule reicht vielleicht nicht",
            "Laut Spoolman fehlt Filament. Der Drucker pausiert, wenn die Spule leer ist.",
            f"#/print/{file_id}",
            f"slice-{sid}",
            user_id=user_id,
        )


async def _send(job_id: int, start: bool) -> None:
    conn = db.connect()
    try:
        j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
        s = row(conn.execute("SELECT * FROM slices WHERE id = ?", (j["slice_id"],)))
        result = json.loads(s["result"] or "{}")
        path = config.SLICES_DIR / str(s["id"]) / result.get("output", "")
        out_ext = ".gcode.3mf" if path.name.endswith(".gcode.3mf") else ".gcode"
        remote_name = f"{files3d.safe_stem(j['name'], 40)}_{job_id}{out_ext}"
        a = manager.adapters.get(j["printer_id"])
        if not a:
            raise PrinterError("printer_not_found")
        if not path.exists():
            raise PrinterError("slice_missing")
        remote = await a.send_job(path, remote_name, json.loads(j["mapping"]), start, json.loads(j["options"]))
        _set_job(
            conn,
            job_id,
            status="printing" if start else "uploaded",
            remote_file=remote,
            started_at=_now() if start else None,
            error=None,
        )
        if start and json.loads(j["options"] or "{}").get("skip"):
            asyncio.create_task(_apply_skip(job_id))
    except asyncio.CancelledError:
        raise
    except PrinterError as e:
        _set_job(
            conn,
            job_id,
            status="failed",
            error=json.dumps({"code": e.code, "detail": e.detail[:300]}),
            finished_at=_now(),
        )
    except Exception as e:  # noqa: BLE001
        log.exception("Job %s", job_id)
        _set_job(
            conn,
            job_id,
            status="failed",
            error=json.dumps({"code": "send_failed", "detail": str(e)[:300]}),
            finished_at=_now(),
        )
    finally:
        conn.close()
        _job_tasks.pop(job_id, None)
    await _broadcast_job(job_id)


@router.get("/jobs")
def list_jobs(
    printer_id: int | None = None, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    q = (
        "SELECT * FROM jobs WHERE (status IN ('queued','sending','printing','uploaded') "
        "OR id IN (SELECT id FROM jobs ORDER BY id DESC LIMIT 20))"
    )
    args: list = []
    if printer_id:
        q += " AND printer_id = ?"
        args.append(printer_id)
    q += " ORDER BY CASE status WHEN 'printing' THEN 0 WHEN 'sending' THEN 1 WHEN 'queued' THEN 2 ELSE 3 END, position, id DESC"
    return {"jobs": [public_job(r) for r in rows(conn.execute(q, args))]}


class StartIn(BaseModel):
    plate_confirmed: bool = False


@router.post("/jobs/{job_id}/start")
async def start_job(
    job_id: int, body: StartIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
    if not j:
        raise HTTPException(404, {"code": "job_not_found"})
    if j["status"] not in ("queued", "uploaded", "failed"):
        raise HTTPException(409, {"code": "job_not_startable"})
    mapping = json.loads(j["mapping"])
    _ensure_can_start(j["printer_id"], mapping, body.plate_confirmed)
    if body.plate_confirmed:
        await _mark_plate_clear(j["printer_id"])
    _set_job(conn, job_id, status="sending", error=None, finished_at=None)
    _job_tasks[job_id] = asyncio.create_task(_send(job_id, start=True))
    await _broadcast_job(job_id)
    return public_job(row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))))


# --- Skipping objects --------------------------------------------------------------


def _slice_objects(s: dict | None) -> list[dict]:
    if not s:
        return []
    result = json.loads(s["result"] or "{}")
    try:
        return objects.for_slice(config.SLICES_DIR / str(s["id"]), result.get("output") or "")
    except (OSError, zipfile.BadZipFile, ValueError):
        log.exception("Objects of slice %s", s["id"])
        return []


def _bed(model_id: str) -> list[float] | None:
    try:
        m = catalog.model(model_id)
        flat = m.get("machine_flat") or slicer.library().flat("machine", m["machine"], m["vendor"])
        return list(scene.bed_size(flat))
    except Exception:  # noqa: BLE001
        return None


def _running_job(conn, printer_id: int, state: dict) -> dict | None:
    """Our job the printer is running (also one already marked as ended)."""
    for j in rows(
        conn.execute(
            "SELECT * FROM jobs WHERE printer_id = ? AND remote_file IS NOT NULL "
            "ORDER BY status = 'printing' DESC, id DESC LIMIT 20",
            (printer_id,),
        )
    ):
        if _matches(j, state):
            return j
    return None


def _printer_objects(conn, printer_id: int) -> dict:
    a = manager.adapters.get(printer_id)
    prow = load_row(conn, printer_id)
    if not a or not prow:
        raise HTTPException(404, {"code": "printer_not_found"})
    st = a.state
    busy = st.get("status") in BUSY
    job = _running_job(conn, printer_id, st) if busy else None
    own = _slice_objects(row(conn.execute("SELECT * FROM slices WHERE id = ?", (job["slice_id"],))) if job else None)
    live = a.printer_objects() if busy else []
    if live:
        names = {o["id"].upper(): o["name"] for o in own}
        objs = [
            {
                "id": o["id"],
                "name": names.get(o["id"].upper()) or objects.pretty(o["id"]),
                "polygon": [[round(float(x), 1), round(float(y), 1)] for x, y in o["polygon"]],
            }
            for o in live
        ]
    else:
        objs = own if busy else []
    return {
        "objects": objs,
        "skipped": list(st.get("skipped_objects") or []),
        "current": st.get("current_object"),
        "bed": _bed(prow["model"]),
        "job_id": job["id"] if job else None,
    }


@router.get("/printers/{printer_id}/objects")
def printer_objects(printer_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Objects of the running print: outline, which are skipped, which is printing."""
    return _printer_objects(conn, printer_id)


class SkipIn(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=200)


def _check_skip(ids: list[str], objs: list[dict], skipped: list[str]) -> list[str]:
    known = {o["id"].upper() for o in objs}
    new = [i for i in dict.fromkeys(ids) if i.upper() not in {x.upper() for x in skipped}]
    if any(i.upper() not in known for i in new):
        raise HTTPException(400, {"code": "object_unknown"})
    if known and known <= {x.upper() for x in [*skipped, *new]}:
        raise HTTPException(409, {"code": "skip_all"})  # that's cancelling the print
    return new


@router.post("/printers/{printer_id}/objects/skip")
async def skip_printer_objects(
    printer_id: int, body: SkipIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Skip objects of the running print. Can't be undone."""
    data = _printer_objects(conn, printer_id)
    if manager.adapters[printer_id].state.get("status") not in BUSY:
        raise HTTPException(409, {"code": "printer_not_printing"})
    new = _check_skip(body.ids, data["objects"], data["skipped"])
    if new:
        try:
            await manager.adapters[printer_id].skip_objects(new)
        except PrinterError as e:
            raise HTTPException(409, {"code": e.code, "detail": e.detail}) from None
    if data["job_id"]:
        j = row(conn.execute("SELECT options FROM jobs WHERE id = ?", (data["job_id"],)))
        opts = json.loads(j["options"] or "{}")
        opts["skip"] = list(dict.fromkeys([*(opts.get("skip") or []), *new]))
        with transaction(conn):
            _set_job(conn, data["job_id"], options=json.dumps(opts))
        await _broadcast_job(data["job_id"])
    return {"ok": True, "skipped": new}


def _job_with_objects(conn, job_id: int) -> tuple[dict, list[dict]]:
    j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
    if not j:
        raise HTTPException(404, {"code": "job_not_found"})
    return j, _slice_objects(row(conn.execute("SELECT * FROM slices WHERE id = ?", (j["slice_id"],))))


@router.get("/jobs/{job_id}/objects")
def job_objects(job_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Objects of a job's plate and the ones chosen to skip at the start."""
    j, objs = _job_with_objects(conn, job_id)
    prow = load_row(conn, j["printer_id"])
    return {
        "objects": objs,
        "skipped": json.loads(j["options"] or "{}").get("skip") or [],
        "bed": _bed(prow["model"]) if prow else None,
    }


@router.put("/jobs/{job_id}/skip")
async def set_job_skip(
    job_id: int, body: SkipIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Choose objects to skip before the job starts; sent to the printer once it runs it."""
    j, objs = _job_with_objects(conn, job_id)
    if j["status"] not in ("queued", "uploaded", "failed"):
        raise HTTPException(409, {"code": "job_running"})
    _check_skip(body.ids, objs, [])
    opts = json.loads(j["options"] or "{}")
    opts["skip"] = list(dict.fromkeys(body.ids))
    if not opts["skip"]:
        opts.pop("skip")
    with transaction(conn):
        _set_job(conn, job_id, options=json.dumps(opts))
    await _broadcast_job(job_id)
    return public_job(row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))))


async def _apply_skip(job_id: int) -> None:
    """Objects chosen before the start: send them once the printer runs the job (Klipper only after the
    G-code defined its objects). Checked and sent again: while preparing a printer may not take it."""
    sent, last = 0, 0.0
    loop = asyncio.get_running_loop()
    for _ in range(600):  # ~20 min
        await asyncio.sleep(2)
        conn = db.connect()
        try:
            j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
        finally:
            conn.close()
        ids = json.loads(j["options"] or "{}").get("skip") or [] if j else []
        a = manager.adapters.get(j["printer_id"]) if j else None
        if not ids or not a or j["status"] != "printing":
            return
        st = a.state
        if st.get("status") not in BUSY or not _matches(j, st):
            continue
        if a.protocol == "moonraker" and not a.printer_objects():
            continue
        done = {x.upper() for x in st.get("skipped_objects") or []}
        missing = [i for i in ids if i.upper() not in done]
        if not missing:
            return
        if sent >= 5:
            log.warning("Job %s: printer doesn't skip %s", job_id, missing)
            return
        if sent and loop.time() - last < 20:
            continue
        try:
            await a.skip_objects(missing)
        except PrinterError as e:
            log.warning("Job %s: skip %s: %s", job_id, missing, e)
            if e.code in ("object_unknown", "not_supported"):
                return
        sent, last = sent + 1, loop.time()


# --- Print again ---------------------------------------------------------------------


def _can_remap(printer_id: int) -> bool:
    """Can the printer take another filament → slot assignment at the start, without new G-code?
    Bambu: ams_mapping of the start command, U1: MAP_TABLE, QIDI Box: value_t variables (SAVE_VARIABLE).
    Other Klipper printers and Prusa can't."""
    a = manager.adapters.get(printer_id)
    return bool(a) and (a.protocol == "bambu" or getattr(a, "_u1", False) or getattr(a, "_box", False))


def _repeat_info(conn, j: dict) -> dict:
    s = row(conn.execute("SELECT * FROM slices WHERE id = ?", (j["slice_id"],)))
    result = json.loads(s["result"] or "{}") if s else {}
    out = config.SLICES_DIR / str(s["id"]) / (result.get("output") or "") if s else None
    f = row(conn.execute("SELECT id FROM files WHERE id = ? AND deleted_at IS NULL", (s["file_id"],))) if s else None
    old = json.loads(j["mapping"] or "[]")
    types = result.get("filament_types") or []
    colours = result.get("filament_colours") or []
    fils = [
        {
            "index": i,
            "slot": m,
            "type": types[i] if i < len(types) else None,
            "color": colours[i] if i < len(colours) else None,
        }
        for i, m in enumerate(old)
        if m is not None and m >= 0
    ]
    return {
        "job_id": j["id"],
        "name": j["name"],
        "printer_id": j["printer_id"],
        "slice_id": j["slice_id"],
        "file_id": f["id"] if f else None,
        "filaments": fils,
        "options": json.loads(j["options"] or "{}"),
        "slice_ready": bool(s and s["status"] == "done" and out and out.is_file()),
        "can_remap": _can_remap(j["printer_id"]),
    }


def _repeat_job(conn, job_id: int, user: dict) -> dict:
    j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
    if not j or (j["user_id"] != user["id"] and user["role"] != "admin"):
        raise HTTPException(404, {"code": "job_not_found"})
    return j


@router.get("/jobs/{job_id}/repeat")
def repeat_info(job_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """What "Print again" needs: the filaments with their slot, whether the slice result is still there and
    whether the printer can take another assignment without slicing again."""
    return _repeat_info(conn, _repeat_job(conn, job_id, user))


class RepeatIn(BaseModel):
    slots: dict[int, int] = Field(default_factory=dict)  # filament index → tool/slot (only the changed ones)
    action: Literal["print", "queue"] = "print"
    plate_confirmed: bool = False


@router.post("/jobs/{job_id}/repeat")
async def repeat_job(
    job_id: int, body: RepeatIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    """Print the same G-code again, optionally with other slots for its filaments. 409 needs_slice if that
    takes new G-code: result deleted, printer can't reassign, or the slot holds another material."""
    j = _repeat_job(conn, job_id, user)
    info = _repeat_info(conn, j)
    if not info["slice_ready"]:
        raise HTTPException(409, {"code": "needs_slice", "reason": "slice_gone"})
    mapping = json.loads(j["mapping"] or "[]")
    used = {f["index"]: f for f in info["filaments"]}
    a = manager.adapters.get(j["printer_id"])
    tools = {t["index"]: t for t in (a.state.get("tools") or [])} if a else {}
    for i, slot in body.slots.items():
        if i not in used:
            raise HTTPException(400, {"code": "filament_unknown"})
        if slot == mapping[i]:
            continue
        if not info["can_remap"]:
            raise HTTPException(409, {"code": "needs_slice", "reason": "no_remap"})
        tool = tools.get(slot)
        if not tool or tool.get("empty"):
            raise HTTPException(400, {"code": "slot_unknown"})
        have, want = str(tool.get("type") or "").upper(), str(used[i]["type"] or "").upper()
        if have and want and have != want:
            raise HTTPException(409, {"code": "needs_slice", "reason": "material"})
        mapping[i] = slot
    s = row(conn.execute("SELECT * FROM slices WHERE id = ?", (j["slice_id"],)))
    opts = {k: v for k, v in info["options"].items() if k != "skip"}
    return await _new_job(conn, s, user["id"], body.action, opts, body.plate_confirmed, mapping=mapping)


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Take a waiting job out of the queue. Running prints are cancelled at the printer."""
    j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
    if not j:
        raise HTTPException(404, {"code": "job_not_found"})
    if j["status"] not in ("queued", "uploaded", "failed"):
        raise HTTPException(409, {"code": "job_running"})
    _set_job(conn, job_id, status="cancelled", finished_at=_now())
    await _broadcast_job(job_id)
    return {"ok": True}


# --- Printer state changes → jobs ---------------------------------------------


def _matches(job: dict, state: dict) -> bool:
    remote = job.get("remote_file") or ""
    stem = Path(remote).name.removesuffix(".gcode.3mf").removesuffix(".gcode")
    hay = f"{state.get('job_file') or ''} {state.get('job_name') or ''}"
    return bool(stem) and stem in hay


async def on_printer_change(printer_id: int, prev: dict, cur: dict) -> None:
    conn = db.connect()
    changed = []
    ended: list[tuple[int, float]] = []  # (job, printed share) for the usage
    try:
        done_rows = rows(
            conn.execute("SELECT * FROM jobs WHERE printer_id = ? AND status IN ('printing')", (printer_id,))
        )
        for j in done_rows:
            if not _matches(j, cur):
                # printer prints something else and our job is no longer on → cancelled
                if cur.get("status") in ("printing", "preparing") and prev.get("status") not in (None, "offline"):
                    _set_job(conn, j["id"], status="cancelled", finished_at=_now())
                    changed.append(j["id"])
                continue
            st = cur.get("status")
            part = prev.get("progress") or cur.get("progress") or 0
            if st == "finished" and prev.get("status") in BUSY:
                # only after the printer ran it: right after sending, Bambu reports the new file while still FINISH
                _set_job(conn, j["id"], status="done", finished_at=_now())
                changed.append(j["id"])
                ended.append((j["id"], 1.0))
            elif st == "error":
                _set_job(
                    conn,
                    j["id"],
                    status="failed",
                    error=json.dumps({"code": "printer_error", "detail": str(cur.get("error") or "")}),
                    finished_at=_now(),
                )
                changed.append(j["id"])
                ended.append((j["id"], part))
            elif st == "idle" and prev.get("status") in ("printing", "paused", "preparing"):
                _set_job(conn, j["id"], status="cancelled", finished_at=_now())
                changed.append(j["id"])
                ended.append((j["id"], part))
    finally:
        conn.close()
    for jid in changed:
        await _broadcast_job(jid)
    for jid, part in ended:
        try:
            stats.keep_thumb(jid, next(j["slice_id"] for j in done_rows if j["id"] == jid))
        except Exception:  # noqa: BLE001
            log.exception("Preview image for job %s", jid)
        try:
            await spools.record_job(jid, part)
        except Exception:  # noqa: BLE001
            log.exception("Usage for job %s", jid)


manager.listeners.append(on_printer_change)


# --- Cleanup --------------------------------------------------------------------------

SLICE_KEEP_HOURS = 48
REPEAT_KEEP_DAYS = 7  # result of a print stays this long after it ended, for "Print again" without slicing


def cleanup_slices(conn) -> int:
    """Delete old slice folders unless they belong to a job that can still start or ended in the last days.
    After a restart mark hanging slices as cancelled."""
    running = ",".join(str(i) for i in _slice_tasks) or "0"
    conn.execute(
        "UPDATE slices SET status = 'failed', error = ?, finished_at = ? "
        f"WHERE status IN ('queued', 'slicing', 'device') AND id NOT IN ({running})",
        (json.dumps({"code": "slice_failed", "detail": "restart"}), _now()),
    )
    keep = {
        r[0]
        for r in conn.execute(
            "SELECT slice_id FROM jobs WHERE status IN ('queued', 'sending', 'printing', 'uploaded', 'failed') "
            "OR finished_at > datetime('now', ?) "
            "UNION SELECT slice_id FROM orders WHERE status IN ('slicing', 'ready') AND slice_id IS NOT NULL",
            (f"-{REPEAT_KEEP_DAYS} days",),
        )
    }
    old = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM slices WHERE created_at < datetime('now', ?)", (f"-{SLICE_KEEP_HOURS} hours",)
        )
    ]
    removed = 0
    for sid in old:
        if sid in keep:
            continue
        d = config.SLICES_DIR / str(sid)
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
    # folders without a database entry (e.g. after a reset)
    if config.SLICES_DIR.exists():
        ids = {r[0] for r in conn.execute("SELECT id FROM slices")}
        for d in config.SLICES_DIR.iterdir():
            if d.is_dir() and d.name.isdigit() and int(d.name) not in ids:
                shutil.rmtree(d, ignore_errors=True)
                removed += 1
    conn.commit()
    return removed


def _cleanup_once() -> None:
    conn = db.connect()
    try:
        n = cleanup_slices(conn)
        if n:
            log.info("Cleaned up: %d old slice folders", n)
    except Exception:  # noqa: BLE001
        log.exception("Cleanup")
    finally:
        conn.close()


async def cleanup_loop() -> None:
    while True:
        await asyncio.to_thread(_cleanup_once)  # deletes whole slice folders: not in the event loop
        await asyncio.sleep(6 * 3600)
