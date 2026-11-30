"""Zeitraffer der Drucker ansehen, laden und löschen.

Die Videos liegen auf dem Drucker (U1: Moonraker-Wurzel „timelapse“, Bambu: /timelapse auf der microSD).
Zum Ansehen lädt das Backend ein Video einmal in `DATA_DIR/timelapses/<drucker>/` und liefert es von dort
(mit Range, damit der Browser spulen kann). Bambu-P1/A1 nehmen AVI (MJPEG) auf, das Browser nicht abspielen;
ffmpeg macht daraus MP4 (H.264). Ungenutzte Videos löscht das Backend nach 14 Tagen bzw. ab 3 GB.
"""
from __future__ import annotations

import asyncio
import logging
import re
import shutil
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response

from . import config
from .auth import current_user
from .printers.base import PrinterError
from .printers.manager import manager

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/printers", tags=["timelapse"])

KEEP_DAYS = 14
MAX_BYTES = 3 * 1024 ** 3
_NAME = re.compile(r"^[^/\\\x00]{1,200}$")

_tasks: dict[tuple[int, str], asyncio.Task] = {}
_errors: dict[tuple[int, str], str] = {}
_lists: dict[int, tuple[float, list[dict]]] = {}  # kurzer Zwischenspeicher der Listen (FTPS ist langsam)


def cache_dir(printer_id: int) -> Path:
    return config.DATA_DIR / "timelapses" / str(int(printer_id))


def _video_path(printer_id: int, name: str) -> Path:
    stem = re.sub(r"[^A-Za-z0-9._-]", "_", name.rsplit(".", 1)[0])[:150]
    return cache_dir(printer_id) / f"{stem}.mp4"


def _adapter(printer_id: int):
    a = manager.adapters.get(printer_id)
    if not a:
        raise HTTPException(404, {"code": "printer_not_found"})
    return a


def _err(e: PrinterError) -> HTTPException:
    return HTTPException(404 if e.code == "timelapse_not_found" else 409, {"code": e.code, "detail": e.detail})


async def _list(printer_id: int, fresh: bool = False) -> list[dict]:
    hit = _lists.get(printer_id)
    if hit and not fresh and time.monotonic() - hit[0] < 30:
        return hit[1]
    try:
        items = await _adapter(printer_id).timelapses()
    except PrinterError as e:
        raise _err(e) from None
    items.sort(key=lambda x: -(x.get("modified") or 0))
    _lists[printer_id] = (time.monotonic(), items)
    return items


async def _find(printer_id: int, name: str) -> dict:
    if not _NAME.match(name or ""):
        raise HTTPException(404, {"code": "timelapse_not_found"})
    for fresh in (False, True):
        for it in await _list(printer_id, fresh):
            if it["name"] == name:
                return it
    raise HTTPException(404, {"code": "timelapse_not_found"})


def prune() -> None:
    """Alte bzw. zu viele zwischengespeicherte Videos löschen (zuletzt genutzt bleibt)."""
    root = config.DATA_DIR / "timelapses"
    if not root.exists():
        return
    files = sorted((p for p in root.glob("*/*") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    total = 0
    for p in files:
        st = p.stat()
        total += st.st_size
        if p.suffix != ".mp4" or time.time() - st.st_mtime > KEEP_DAYS * 86400 or total > MAX_BYTES:
            if p.suffix == ".part" and time.time() - st.st_mtime < 3600:
                continue  # wird gerade geladen
            p.unlink(missing_ok=True)


async def _convert(src: Path, dest: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise PrinterError("timelapse_needs_ffmpeg")
    proc = await asyncio.create_subprocess_exec(
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-an", "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-f", "mp4", str(dest),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise PrinterError("timelapse_convert_failed", (err or b"").decode(errors="replace")[-300:])


async def _prepare(printer_id: int, name: str) -> None:
    dest = _video_path(printer_id, name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    raw = dest.with_suffix(".raw.part")
    out = dest.with_suffix(".mp4.part")
    try:
        await _adapter(printer_id).timelapse_fetch(name, raw)
        if name.lower().endswith(".mp4"):
            raw.replace(dest)
        else:
            await _convert(raw, out)
            out.replace(dest)
    finally:
        raw.unlink(missing_ok=True)
        out.unlink(missing_ok=True)


def _status(printer_id: int, name: str) -> dict:
    key = (printer_id, name)
    if _video_path(printer_id, name).exists():
        return {"status": "ready", "url": f"/api/printers/{printer_id}/timelapses/video?name={_q(name)}"}
    t = _tasks.get(key)
    if t and not t.done():
        return {"status": "working"}
    if key in _errors:
        return {"status": "failed", "error": {"code": _errors[key]}}
    return {"status": "missing"}


def _q(name: str) -> str:
    from urllib.parse import quote
    return quote(name, safe="")


@router.get("/{printer_id}/timelapses")
async def list_timelapses(printer_id: int, fresh: bool = False, user: dict = Depends(current_user)):
    items = await _list(printer_id, fresh)
    out = []
    for it in items:
        st = _status(printer_id, it["name"])
        out.append({**it, "ready": st["status"] == "ready", "convert": not it["name"].lower().endswith(".mp4")})
    return {"timelapses": out}


@router.post("/{printer_id}/timelapses/prepare")
async def prepare(printer_id: int, name: str, user: dict = Depends(current_user)):
    """Video zum Ansehen bereitstellen (laden, ggf. umwandeln). Antwort sofort; erneut fragen, bis „ready“."""
    await _find(printer_id, name)
    key = (printer_id, name)
    st = _status(printer_id, name)
    if st["status"] in ("ready", "working"):
        return st
    _errors.pop(key, None)
    prune()

    async def run():
        try:
            await _prepare(printer_id, name)
        except PrinterError as e:
            _errors[key] = e.code
            log.warning("Zeitraffer %s/%s: %s %s", printer_id, name, e.code, e.detail)
        except Exception:  # noqa: BLE001
            _errors[key] = "timelapse_failed"
            log.exception("Zeitraffer %s/%s", printer_id, name)

    _tasks[key] = asyncio.create_task(run())
    await asyncio.sleep(0.05)
    return _status(printer_id, name)


@router.get("/{printer_id}/timelapses/video")
async def video(printer_id: int, name: str, download: bool = False, user: dict = Depends(current_user)):
    p = _video_path(printer_id, name)
    if not p.exists():
        raise HTTPException(404, {"code": "timelapse_not_ready"})
    p.touch()  # zuletzt genutzt
    fname = name.rsplit(".", 1)[0] + ".mp4"
    return FileResponse(p, media_type="video/mp4", filename=fname if download else None,
                        content_disposition_type="attachment" if download else "inline")


@router.get("/{printer_id}/timelapses/thumb")
async def thumb(printer_id: int, name: str, user: dict = Depends(current_user)):
    it = await _find(printer_id, name)
    if not it.get("thumb"):
        raise HTTPException(404, {"code": "no_thumbnail"})
    cached = cache_dir(printer_id) / "thumbs" / (re.sub(r"[^A-Za-z0-9._-]", "_", it["thumb"])[:150])
    if cached.exists():
        data = cached.read_bytes()
    else:
        data = await _adapter(printer_id).timelapse_thumb(it["thumb"])
        if not data:
            raise HTTPException(404, {"code": "no_thumbnail"})
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(data)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.delete("/{printer_id}/timelapses")
async def delete(printer_id: int, name: str, user: dict = Depends(current_user)):
    it = await _find(printer_id, name)
    try:
        await _adapter(printer_id).timelapse_delete(name, it.get("thumb"))
    except PrinterError as e:
        raise _err(e) from None
    _video_path(printer_id, name).unlink(missing_ok=True)
    _lists.pop(printer_id, None)
    return {"ok": True}
