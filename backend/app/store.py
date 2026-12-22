"""Files and slices: paths, lookups with the owner check, storing a model in the library.

The low-level part of the printing package that other modules need (calibration, troubleshoot, samples, stats, orders),
so they don't import the printing router and its dependencies.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import os
import shutil
import threading
from pathlib import Path

from fastapi import HTTPException

from . import config
from .db import row, transaction
from .engine import files3d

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


def own_file(conn, file_id: int, user: dict) -> dict:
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


# --- Packed STL copies -------------------------------------------------------------------
# Binary STL packs by 20-85 % (measured: organic models ~20-40 %, CAD parts 65-85 %), but gzip only manages
# ~40-60 MB/s per core. Packed on every request, a large model would come slower over the LAN than unpacked.
# So it is packed once in the background (after the upload, older files on their first request) and kept
# next to the model; requests then only read a file.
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


# --- Slices ---------------------------------------------------------------------------


def own_slice(conn, sid: int, user: dict) -> dict:
    r = row(conn.execute("SELECT * FROM slices WHERE id = ?", (sid,)))
    if not r or (r["user_id"] != user["id"] and user["role"] != "admin"):
        raise HTTPException(404, {"code": "slice_not_found"})
    return r
