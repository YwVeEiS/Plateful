"""Files in the library: streaming upload, list, model and preview downloads, rename, delete, scene."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
import shutil
import sqlite3
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from python_multipart.multipart import MultipartParseError, MultipartParser, parse_options_header
from starlette.requests import ClientDisconnect

from .. import config, db, stats
from ..auth import current_user
from ..db import get_app_settings, get_db, row, rows, transaction
from ..engine import files3d, scene
from ..store import (
    file_dir,
    model_path,
    pack_stl_later,
    public_file,
    stl_gz,
    store_model,
)
from ..store import own_file as _get_file
from .common import _now, _slice_tasks

router = APIRouter(prefix="/api", tags=["printing"])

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


# STL models are served from a packed copy when there is one (store.py: stl_gz, pack_stl_later).
STL_TYPE = "model/stl"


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
