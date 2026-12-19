"""View, download and delete the printers' timelapses.

The videos live on the printer (U1: Moonraker root "timelapse", Bambu: /timelapse on the microSD).
For viewing, the backend downloads a video once to `DATA_DIR/timelapses/<printer>/` and serves it from there
(with Range, so the browser can seek). Bambu P1/A1 record AVI (MJPEG), which browsers don't play;
ffmpeg turns it into MP4 (H.264). The backend deletes unused videos after 14 days or above 3 GB.

Gallery: when a print ends, the backend copies its timelapse (after a short wait, Bambu writes it after the end)
to `DATA_DIR/timelapses/archive/<id>.mp4`, linked to the job. Favorites stay, the rest is deleted after
`timelapse_keep_days` or, oldest first, above `timelapse_max_gb` (app settings).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from . import config, db
from .auth import current_user, iso, now_utc
from .printers.base import PrinterError
from .printers.manager import manager

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["timelapse"])

KEEP_DAYS = 14
MAX_BYTES = 3 * 1024**3
_NAME = re.compile(r"^[^/\\\x00]{1,200}$")

_tasks: dict[tuple[int, str], asyncio.Task] = {}
_errors: dict[tuple[int, str], str] = {}
_lists: dict[int, tuple[float, list[dict]]] = {}  # short cache of the lists (FTPS is slow)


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
    """Delete old or too many cached videos (the most recently used stay)."""
    root = config.DATA_DIR / "timelapses"
    if not root.exists():
        return
    files = sorted(
        (p for p in root.glob("*/*") if p.is_file() and p.parent.name != "archive"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    total = 0
    for p in files:
        st = p.stat()
        total += st.st_size
        if p.suffix != ".mp4" or time.time() - st.st_mtime > KEEP_DAYS * 86400 or total > MAX_BYTES:
            if p.suffix == ".part" and time.time() - st.st_mtime < 3600:
                continue  # being downloaded right now
            p.unlink(missing_ok=True)


async def _convert(src: Path, dest: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise PrinterError("timelapse_needs_ffmpeg")
    proc = await asyncio.create_subprocess_exec(
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(src),
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "26",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(dest),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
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
    return quote(name, safe="")


@router.get("/printers/{printer_id}/timelapses")
async def list_timelapses(printer_id: int, fresh: bool = False, user: dict = Depends(current_user)):
    items = await _list(printer_id, fresh)
    saved = _archived(printer_id)
    out = []
    for it in items:
        st = _status(printer_id, it["name"])
        out.append(
            {
                **it,
                "ready": st["status"] == "ready",
                "convert": not it["name"].lower().endswith(".mp4"),
                "gallery_id": saved.get(it["name"]),
            }
        )
    return {"timelapses": out}


@router.post("/printers/{printer_id}/timelapses/prepare")
async def prepare(printer_id: int, name: str, user: dict = Depends(current_user)):
    """Prepare a video for viewing (download, convert if needed). Answers right away; ask again until "ready"."""
    await _find(printer_id, name)
    key = (printer_id, name)
    st = _status(printer_id, name)
    if st["status"] in ("ready", "working"):
        return st
    _errors.pop(key, None)
    await asyncio.to_thread(prune)

    async def run():
        try:
            await _prepare(printer_id, name)
        except PrinterError as e:
            _errors[key] = e.code
            log.warning("Timelapse %s/%s: %s %s", printer_id, name, e.code, e.detail)
        except Exception:  # noqa: BLE001 – task boundary: the UI shows "timelapse_failed"
            _errors[key] = "timelapse_failed"
            log.exception("Timelapse %s/%s", printer_id, name)

    _tasks[key] = asyncio.create_task(run())
    await asyncio.sleep(0.05)
    return _status(printer_id, name)


@router.get("/printers/{printer_id}/timelapses/video")
def video(printer_id: int, name: str, download: bool = False, user: dict = Depends(current_user)):
    p = _video_path(printer_id, name)
    if not p.exists():
        raise HTTPException(404, {"code": "timelapse_not_ready"})
    p.touch()  # last used
    fname = name.rsplit(".", 1)[0] + ".mp4"
    return FileResponse(
        p,
        media_type="video/mp4",
        filename=fname if download else None,
        content_disposition_type="attachment" if download else "inline",
    )


@router.get("/printers/{printer_id}/timelapses/thumb")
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


@router.delete("/printers/{printer_id}/timelapses")
async def delete(printer_id: int, name: str, user: dict = Depends(current_user)):
    it = await _find(printer_id, name)
    try:
        await _adapter(printer_id).timelapse_delete(name, it.get("thumb"))
    except PrinterError as e:
        raise _err(e) from None
    _video_path(printer_id, name).unlink(missing_ok=True)
    _lists.pop(printer_id, None)
    return {"ok": True}


# --- Gallery: copies on the server ------------------------------------------------------

ARCHIVE_DELAY = 120  # seconds after the print end before the list is read (Bambu writes the video afterwards)
WINDOW_BEFORE = 5 * 60  # video time may be this much before the job start …
WINDOW_AFTER = 15 * 60  # … and this much after its end
NEWEST_WITHIN = 24 * 3600  # without a match by name or time: the newest video, if this recent
BUSY = ("printing", "paused", "preparing")
ENDED = ("finished", "error", "idle")

_archiving: dict[tuple[int, str], asyncio.Task] = {}
_archive_errors: dict[tuple[int, str], str] = {}


def archive_dir() -> Path:
    return config.DATA_DIR / "timelapses" / "archive"


def _ts(text: str | None) -> float | None:
    """Database time (UTC, "YYYY-MM-DD HH:MM:SS") → Unix time."""
    if not text:
        return None
    try:
        return datetime.strptime(text[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC).timestamp()
    except ValueError:
        return None


def title_of(remote_name: str) -> str:
    """Name from the file name ("Model_PLA_1h25m_20260313152041.mp4" → "Model PLA 1h25m"); "" for "video_…"."""
    base = remote_name.rsplit(".", 1)[0]
    if re.match(r"^video_\d{4}-", base):
        return ""
    return re.sub(r"_\d{14}$", "", base).replace("_", " ").strip()


def _archived(printer_id: int) -> dict[str, int]:
    """Remote names in the gallery → id (without deleted copies)."""
    conn = db.connect()
    try:
        return {
            r["remote_name"]: r["id"]
            for r in conn.execute(
                "SELECT id, remote_name FROM timelapses WHERE printer_id = ? AND deleted_at IS NULL", (printer_id,)
            )
        }
    finally:
        conn.close()


def _known(printer_id: int) -> set[str]:
    """Remote names ever copied, deleted ones included: they are not copied again by themselves."""
    conn = db.connect()
    try:
        return {
            r["remote_name"]
            for r in conn.execute("SELECT remote_name FROM timelapses WHERE printer_id = ?", (printer_id,))
        }
    finally:
        conn.close()


def _stem(remote_file: str | None) -> str:
    name = (remote_file or "").rsplit("/", 1)[-1]
    for ext in (".gcode.3mf", ".3mf", ".gcode", ".bgcode"):
        if name.lower().endswith(ext):
            return name[: -len(ext)]
    return name


def pick_video(items: list[dict], skip: set[str], job: dict | None, ended: float) -> dict | None:
    """The video of a print: name contains the G-code name (U1), else the video time lies between job start and
    end + 15 min (Bambu), else the newest one of the last day. Videos in `skip` are already in the gallery."""
    cands = [it for it in items if it["name"] not in skip]
    if not cands:
        return None
    newest = lambda xs: max(xs, key=lambda it: it.get("modified") or 0)  # noqa: E731
    stem = _stem(job.get("remote_file")) if job else ""
    if len(stem) >= 3:
        by_name = [it for it in cands if stem.lower() in it["name"].lower()]
        if by_name:
            return newest(by_name)
    start = _ts(job.get("started_at") or job.get("created_at")) if job else None
    end = (_ts(job.get("finished_at")) if job else None) or ended
    if start:
        in_time = [
            it for it in cands if it.get("modified") and start - WINDOW_BEFORE <= it["modified"] <= end + WINDOW_AFTER
        ]
        if in_time:
            return newest(in_time)
    recent = [it for it in cands if (it.get("modified") or 0) >= end - NEWEST_WITHIN]
    return newest(recent) if recent else None


def _job_for(conn, printer_id: int, it: dict) -> dict | None:
    """For a video copied by hand: the job whose G-code name is in the video name, else the one running at its time."""
    jobs = db.rows(
        conn.execute(
            "SELECT * FROM jobs WHERE printer_id = ? AND status IN ('done', 'failed', 'cancelled') "
            "ORDER BY id DESC LIMIT 200",
            (printer_id,),
        )
    )
    for j in jobs:
        stem = _stem(j.get("remote_file"))
        if len(stem) >= 3 and stem.lower() in it["name"].lower():
            return j
    m = it.get("modified")
    if m:
        for j in jobs:
            start, end = _ts(j.get("started_at")), _ts(j.get("finished_at"))
            if start and end and start - WINDOW_BEFORE <= m <= end + WINDOW_AFTER:
                return j
    return None


async def _probe_seconds(path: Path) -> float | None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    proc = await asyncio.create_subprocess_exec(
        ffmpeg, "-hide_banner", "-i", str(path), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
    )
    _, err = await proc.communicate()
    m = re.search(rb"Duration: (\d+):(\d\d):(\d\d(?:\.\d+)?)", err or b"")
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


async def _frame(path: Path, at: float, dest: Path) -> bool:
    """A still from the middle of the video as preview image (ffmpeg)."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    proc = await asyncio.create_subprocess_exec(
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{max(0.0, at):.2f}",
        "-i",
        str(path),
        "-frames:v",
        "1",
        "-vf",
        "scale=480:-2",
        "-q:v",
        "5",
        "-f",
        "image2",
        str(dest),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    await proc.wait()
    return proc.returncode == 0 and dest.exists() and dest.stat().st_size > 0


async def archive(printer_id: int, it: dict, job: dict | None) -> int:
    """Copy a printer video into the gallery (download, convert AVI, preview image). Returns the gallery id."""
    name = it["name"]
    adir = archive_dir()
    adir.mkdir(parents=True, exist_ok=True)
    cached = _video_path(printer_id, name)
    tmp = adir / f".{printer_id}-{int(time.time() * 1000)}.mp4.part"
    try:
        if cached.exists():
            await asyncio.to_thread(shutil.copyfile, cached, tmp)  # videos are large
        else:
            await _prepare(printer_id, name)
            cached.replace(tmp)
        seconds = await _probe_seconds(tmp)
        recorded = iso(datetime.fromtimestamp(it["modified"], UTC)) if it.get("modified") else None
        if job and job.get("started_at"):
            recorded = job["started_at"]
        conn = db.connect()
        try:
            old = db.row(
                conn.execute("SELECT id FROM timelapses WHERE printer_id = ? AND remote_name = ?", (printer_id, name))
            )
            values = (
                job["id"] if job else None,
                (job or {}).get("name") or title_of(name),
                tmp.stat().st_size,
                seconds,
                recorded,
            )
            if old:
                tid = old["id"]
                conn.execute(
                    "UPDATE timelapses SET job_id = ?, name = ?, size = ?, seconds = ?, recorded_at = ?, "
                    "deleted_at = NULL, created_at = ? WHERE id = ?",
                    (*values, iso(now_utc()), tid),
                )
            else:
                tid = conn.execute(
                    "INSERT INTO timelapses(job_id, name, size, seconds, recorded_at, printer_id, remote_name) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (*values, printer_id, name),
                ).lastrowid
            video = adir / f"{tid}.mp4"
            tmp.replace(video)
            thumb = adir / f"{tid}.jpg"
            data = None
            if it.get("thumb"):
                try:
                    data = await manager.adapters[printer_id].timelapse_thumb(it["thumb"])
                except Exception as e:  # noqa: BLE001 – adapter call (any connection error): a frame of the video instead
                    log.info("Timelapse %s/%s: no thumbnail from the printer (%s)", printer_id, name, e)
                    data = None
            if data:
                thumb.write_bytes(data)
            elif not await _frame(video, (seconds or 0) / 2, thumb):
                thumb.unlink(missing_ok=True)
            conn.execute(
                "UPDATE timelapses SET file = ?, thumb = ? WHERE id = ?",
                (video.name, thumb.name if thumb.exists() else None, tid),
            )
            conn.commit()
        finally:
            conn.close()
    finally:
        tmp.unlink(missing_ok=True)
    await asyncio.to_thread(prune_archive)
    return tid


def prune_archive() -> int:
    """Delete gallery copies that are not favorites: older than `timelapse_keep_days`, then the oldest while all
    copies together are above `timelapse_max_gb`. Returns how many were deleted."""
    conn = db.connect()
    try:
        s = db.get_app_settings(conn)
        keep = float(s.get("timelapse_keep_days") or 0)
        limit = float(s.get("timelapse_max_gb") or 0) * 1024**3
        items = db.rows(
            conn.execute(
                "SELECT id, size, favorite, created_at FROM timelapses WHERE deleted_at IS NULL ORDER BY created_at, id"
            )
        )
        now = time.time()
        gone = []
        total = sum(r["size"] or 0 for r in items)
        for r in items:
            if r["favorite"]:
                continue
            old = keep > 0 and now - (_ts(r["created_at"]) or now) > keep * 86400
            if old or (limit > 0 and total > limit):
                gone.append(r["id"])
                total -= r["size"] or 0
        for tid in gone:
            _drop_files(tid)
            conn.execute(
                "UPDATE timelapses SET deleted_at = ?, file = NULL, thumb = NULL WHERE id = ?", (iso(now_utc()), tid)
            )
        conn.commit()
        return len(gone)
    finally:
        conn.close()


def _drop_files(tid: int) -> None:
    for ext in ("mp4", "jpg"):
        (archive_dir() / f"{tid}.{ext}").unlink(missing_ok=True)


def _wants_timelapse(printer_id: int, job: dict | None) -> bool:
    """Did the print record one? Bambu only when switched on for the job; U1 unless switched off (printer default).
    Prints started at the printer (no job): look anyway."""
    if not job:
        return True
    try:
        opts = json.loads(job.get("options") or "{}")
    except ValueError:
        opts = {}
    return bool(opts.get("timelapse", manager.capabilities(printer_id)["timelapse_default"]))


async def archive_after_print(printer_id: int, ended: float) -> int | None:
    """After a print end: find its video on the printer and copy it into the gallery."""
    if printer_id not in manager.adapters:
        return None
    conn = db.connect()
    try:
        job = db.row(
            conn.execute(
                "SELECT * FROM jobs WHERE printer_id = ? AND status IN ('done', 'failed', 'cancelled') "
                "AND finished_at IS NOT NULL ORDER BY finished_at DESC, id DESC LIMIT 1",
                (printer_id,),
            )
        )
    finally:
        conn.close()
    if job and (_ts(job["finished_at"]) or 0) < ended - 15 * 60:
        job = None  # that one ended long ago: this print was started at the printer
    if not _wants_timelapse(printer_id, job):
        return None
    try:
        items = await manager.adapters[printer_id].timelapses()
    except Exception as e:  # noqa: BLE001 – adapter call (any connection error): try again after the next print
        log.info("Timelapse gallery: list of printer %s not available (%s)", printer_id, e)
        return None
    it = pick_video(items, _known(printer_id), job, ended)
    if not it:
        return None
    key = (printer_id, it["name"])
    if key in _archiving and not _archiving[key].done():
        return None
    _archiving[key] = asyncio.current_task()
    try:
        return await archive(printer_id, it, job)
    except Exception:  # noqa: BLE001 – called after each print: a failed copy must not disturb the rest
        log.exception("Timelapse gallery: copy of %s/%s", printer_id, it["name"])
        return None


async def on_printer_change(printer_id: int, prev: dict, cur: dict) -> None:
    if prev.get("status") in BUSY and cur.get("status") in ENDED:
        ended = time.time()

        async def later():
            await asyncio.sleep(ARCHIVE_DELAY)
            _lists.pop(printer_id, None)
            await archive_after_print(printer_id, ended)

        asyncio.ensure_future(later())


manager.listeners.append(on_printer_change)


def _public(r: dict) -> dict:
    tid = r["id"]
    return {
        "id": tid,
        "printer_id": r["printer_id"],
        "printer_name": r.get("printer_name") or "",
        "job_id": r["job_id"],
        "name": r["name"] or "",
        "remote_name": r["remote_name"],
        "size": r["size"],
        "seconds": r["seconds"],
        "favorite": bool(r["favorite"]),
        "recorded_at": r["recorded_at"] or r["created_at"],
        "created_at": r["created_at"],
        "video_url": f"/api/timelapses/{tid}/video",
        "thumb_url": f"/api/timelapses/{tid}/thumb" if r["thumb"] else None,
    }


def _get(conn, tid: int) -> dict:
    r = db.row(
        conn.execute(
            "SELECT t.*, p.name AS printer_name FROM timelapses t "
            "LEFT JOIN printers p ON p.id = t.printer_id WHERE t.id = ? AND t.deleted_at IS NULL",
            (tid,),
        )
    )
    if not r or not r["file"]:
        raise HTTPException(404, {"code": "timelapse_not_found"})
    return r


@router.get("/timelapses")
def gallery(
    printer_id: int | None = None, favorite: bool = False, job_id: int | None = None, user: dict = Depends(current_user)
):
    where, args = ["t.deleted_at IS NULL", "t.file IS NOT NULL"], []
    if printer_id is not None:
        where.append("t.printer_id = ?")
        args.append(printer_id)
    if job_id is not None:
        where.append("t.job_id = ?")
        args.append(job_id)
    if favorite:
        where.append("t.favorite = 1")
    conn = db.connect()
    try:
        items = db.rows(
            conn.execute(
                "SELECT t.*, p.name AS printer_name FROM timelapses t LEFT JOIN printers p ON p.id = t.printer_id "
                f"WHERE {' AND '.join(where)} ORDER BY COALESCE(t.recorded_at, t.created_at) DESC, t.id DESC",
                args,
            )
        )
        printers = db.rows(
            conn.execute(
                "SELECT DISTINCT p.id, p.name FROM timelapses t JOIN printers p ON p.id = t.printer_id "
                "WHERE t.deleted_at IS NULL AND t.file IS NOT NULL ORDER BY p.name"
            )
        )
        s = db.get_app_settings(conn)
    finally:
        conn.close()
    return {
        "timelapses": [_public(r) for r in items],
        "printers": printers,
        "keep_days": s["timelapse_keep_days"],
        "max_gb": s["timelapse_max_gb"],
    }


@router.get("/timelapses/{tid}/video")
def gallery_video(tid: int, download: bool = False, user: dict = Depends(current_user)):
    conn = db.connect()
    try:
        r = _get(conn, tid)
    finally:
        conn.close()
    p = archive_dir() / r["file"]
    if not p.exists():
        raise HTTPException(404, {"code": "timelapse_not_found"})
    fname = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", r["name"] or title_of(r["remote_name"]) or "timelapse")[:120] + ".mp4"
    return FileResponse(
        p,
        media_type="video/mp4",
        filename=fname if download else None,
        content_disposition_type="attachment" if download else "inline",
    )


@router.get("/timelapses/{tid}/thumb")
def gallery_thumb(tid: int, user: dict = Depends(current_user)):
    conn = db.connect()
    try:
        r = _get(conn, tid)
    finally:
        conn.close()
    p = archive_dir() / (r["thumb"] or "-")
    if not r["thumb"] or not p.exists():
        raise HTTPException(404, {"code": "no_thumbnail"})
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


class GalleryPatch(BaseModel):
    favorite: bool | None = None
    name: str | None = Field(default=None, max_length=200)


@router.patch("/timelapses/{tid}")
def gallery_patch(tid: int, body: GalleryPatch, user: dict = Depends(current_user)):
    conn = db.connect()
    try:
        _get(conn, tid)
        if body.favorite is not None:
            conn.execute("UPDATE timelapses SET favorite = ? WHERE id = ?", (int(body.favorite), tid))
        if body.name is not None:
            conn.execute("UPDATE timelapses SET name = ? WHERE id = ?", (body.name.strip(), tid))
        conn.commit()
        return _public(_get(conn, tid))
    finally:
        conn.close()


@router.delete("/timelapses/{tid}")
async def gallery_delete(tid: int, remote: bool = False, user: dict = Depends(current_user)):
    """Delete the server copy; with remote=1 also the video on the printer (first, so a refusal keeps the copy)."""
    conn = db.connect()
    try:
        r = _get(conn, tid)
    finally:
        conn.close()
    if remote and r["printer_id"] in manager.adapters:
        pid = r["printer_id"]
        it = next((x for x in await _list(pid, fresh=True) if x["name"] == r["remote_name"]), None)
        if it:
            try:
                await manager.adapters[pid].timelapse_delete(it["name"], it.get("thumb"))
            except PrinterError as e:
                raise _err(e) from None
            _video_path(pid, it["name"]).unlink(missing_ok=True)
            _lists.pop(pid, None)
    _drop_files(tid)
    conn = db.connect()
    try:
        conn.execute(
            "UPDATE timelapses SET deleted_at = ?, file = NULL, thumb = NULL WHERE id = ?", (iso(now_utc()), tid)
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


class GalleryImport(BaseModel):
    printer_id: int
    name: str = Field(max_length=200)


@router.post("/timelapses/import")
async def gallery_import(body: GalleryImport, user: dict = Depends(current_user)):
    """Copy a video from the printer into the gallery by hand. Answers right away; ask again until "ready"."""
    pid, name = body.printer_id, body.name
    key = (pid, name)
    saved = _archived(pid).get(name)
    if saved:
        return {"status": "ready", "id": saved}
    t = _archiving.get(key)
    if t and not t.done():
        return {"status": "working"}
    if key in _archive_errors:
        return {"status": "failed", "error": {"code": _archive_errors.pop(key)}}
    it = await _find(pid, name)

    async def run():
        conn = db.connect()
        try:
            job = _job_for(conn, pid, it)
        finally:
            conn.close()
        try:
            await archive(pid, it, job)
        except PrinterError as e:
            _archive_errors[key] = e.code
            log.warning("Timelapse gallery %s/%s: %s %s", pid, name, e.code, e.detail)
        except Exception:  # noqa: BLE001 – task boundary: the UI shows "timelapse_failed"
            _archive_errors[key] = "timelapse_failed"
            log.exception("Timelapse gallery %s/%s", pid, name)

    _archiving[key] = asyncio.create_task(run())
    await asyncio.sleep(0.05)
    saved = _archived(pid).get(name)
    return {"status": "ready", "id": saved} if saved else {"status": "working"}
