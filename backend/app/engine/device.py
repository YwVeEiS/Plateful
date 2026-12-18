"""Slicing on the user's device (desktop and Android app) while everything else runs through the server.

Ablauf:
1. The server prepares the job as always (slicer.build_command: profiles, project, command) but doesn't start
   Orca; it sets the slice to "device" and waits (runner).
2. The web app in the app fetches the package (job_zip), hands it to the app's built-in backend on 127.0.0.1
   (POST /api/device/slice, protected by the device key) and uploads its result to the server.
3. The server takes the result (accept) and evaluates it like its own run (slicer.collect).

Paths in the package are {W} (work folder); each side picks its own. The device only runs Orca,
with the same retries as the server (slicer.execute).

Reuse: the web app first fetches the lean package (job_zip_lean). Its model file is listed as pieces with their
SHA-256, and the big pieces (the meshes) are left out; the device takes them from its cache, which it fills from
every package it slices. If a piece is missing, the device answers device_cache_miss (an older app rejects the
unknown file names with device_zip_invalid), and the web app fetches the full package (job_zip) as before.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import json
import logging
import re
import shutil
import time
import uuid
import zipfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from .. import config
from ..auth import current_user
from ..db import get_db
from . import slicer

DEVICE_TIMEOUT = 900  # how long the server waits for the device
MAX_ZIP = 1024 * 1024 * 1024  # 1 GB
W = "{W}"

# Files the device may send back (flat, no subfolders)
_RESULT_NAMES = re.compile(r"^(result\.gcode\.3mf|result\.json|device-result\.json)$")
# Files allowed in the server's package
_JOB_NAMES = re.compile(r"^[\w .()@+,-]{1,200}\.(json|3mf|stl|obj|step|stp)$")
_MODEL_NAMES = re.compile(r"^[\w .()@+,-]{1,200}\.(3mf|stl|obj|step|stp)$")

# Reuse (lean package): manifest and pieces have names an older device rejects (device_zip_invalid)
REUSE_MANIFEST = "reuse.manifest"
_PIECE_NAME = re.compile(r"^([0-9a-f]{64})\.piece$")
REUSE_MIN = 64 * 1024  # smaller pieces always travel in the package, bigger ones are cached
CACHE_MAX = 1024 * 1024 * 1024  # device cache, oldest pieces go first
# A 3MF member is cut after each object and before the build items: the meshes stay the same when only the
# placement (build items) changes. Tiny neighbours are merged, so the cut points depend only on the content.
_CUTS = re.compile(rb"</object>|(?=<build[\s>])")

log = logging.getLogger(__name__)

_waits: dict[str, asyncio.Future] = {}


# --- Server -----------------------------------------------------------------------------------------


def runner(set_slice):
    """Runner for slicer.run: put the job ready for the device and wait for the result."""

    async def run(job: slicer.SliceJob, cmd: list[str]):
        w = job.workdir
        start = cmd.index("--slice")  # before it come Orca and possibly a loader of the server (ORCA_PREFIX)
        args = [a.replace(str(w), W) for a in cmd[start:]]
        (w / "device.json").write_text(json.dumps({"args": args, "plate": job.plate}), encoding="utf-8")
        fut = asyncio.get_running_loop().create_future()
        _waits[w.name] = fut
        try:
            await set_slice(int(w.name), status="device")
            res = await asyncio.wait_for(fut, DEVICE_TIMEOUT)
        except TimeoutError:
            raise slicer.SliceError("device_timeout") from None
        finally:
            _waits.pop(w.name, None)
        # the device may only pick the plate (retry with only the wanted plate), nothing else
        sl = str(res.get("slice", "0"))
        if sl not in ("0", str(job.plate)):
            sl = "0"
        final = [*cmd[: start + 1], sl, *cmd[start + 2 :]]
        return res.get("code"), str(res.get("log", ""))[-200_000:], final, float(res.get("secs") or 0)

    return run


def waiting(workdir: Path) -> bool:
    return workdir.name in _waits


def job_zip(workdir: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for p in sorted(workdir.iterdir()):
            if p.is_file() and (p.name == "device.json" or _JOB_NAMES.match(p.name)):
                z.write(p, p.name)
    return buf.getvalue()


def _pieces(data: bytes) -> list[bytes]:
    out, start = [], 0
    for cut in [m.end() for m in _CUTS.finditer(data)] + [len(data)]:
        if cut > start and (cut - start >= REUSE_MIN or cut == len(data)):
            out.append(data[start:cut])
            start = cut
    return out


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _model_pieces(path: Path):
    """Members of a 3MF with their pieces: (name, [bytes]). Other model files are one piece (the whole file)."""
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if not info.is_dir():
                yield info.filename, _pieces(z.read(info))


def job_zip_lean(workdir: Path) -> bytes:
    """Package like job_zip, but the model files as pieces: small ones inside, big ones only by SHA-256."""
    files, inline = [], {}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for p in sorted(workdir.iterdir()):
            if not p.is_file() or not (p.name == "device.json" or _JOB_NAMES.match(p.name)):
                continue
            if not _MODEL_NAMES.match(p.name) or p.stat().st_size < REUSE_MIN:
                z.write(p, p.name)
                continue
            if not zipfile.is_zipfile(p):
                files.append({"name": p.name, "pieces": [_file_sha(p)]})
                continue
            members = []
            for name, pieces in _model_pieces(p):
                shas = []
                for piece in pieces:
                    sha = _sha(piece)
                    shas.append(sha)
                    if len(piece) < REUSE_MIN and sha not in inline:
                        inline[sha] = True
                        z.writestr(f"{sha}.piece", piece)
                members.append({"name": name, "pieces": shas})
            files.append({"name": p.name, "members": members})
        z.writestr(REUSE_MANIFEST, json.dumps({"v": 1, "files": files}))
    return buf.getvalue()


def _extract(data: bytes, dest: Path, allowed: re.Pattern) -> list[str]:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise HTTPException(400, {"code": "device_zip_invalid"}) from None
    names = []
    with z:
        total = 0
        for info in z.infolist():
            name = info.filename
            if info.is_dir() or "/" in name or "\\" in name or not allowed.match(name):
                raise HTTPException(400, {"code": "device_zip_invalid", "detail": name[:100]})
            total += info.file_size
            if total > MAX_ZIP * 2:
                raise HTTPException(413, {"code": "device_zip_too_big"})
        for info in z.infolist():
            with z.open(info) as src, open(dest / info.filename, "wb") as out:
                shutil.copyfileobj(src, out)
            names.append(info.filename)
    return names


def accept(workdir: Path, data: bytes) -> None:
    """Take the device's result; the waiting runner evaluates it."""
    _waiting_future(workdir)
    resolve(workdir, unpack(workdir, data))


async def accept_async(workdir: Path, data: bytes) -> None:
    """accept with the unpacking (a result can be tens of MB) in a worker thread."""
    _waiting_future(workdir)
    res = await asyncio.to_thread(unpack, workdir, data)
    resolve(workdir, res)


def _waiting_future(workdir: Path) -> asyncio.Future:
    fut = _waits.get(workdir.name)
    if fut is None or fut.done():
        raise HTTPException(409, {"code": "device_not_waiting"})
    return fut


def unpack(workdir: Path, data: bytes) -> dict:
    """Extract the device's result zip into the slice folder and read its device-result.json (no event loop needed)."""
    names = _extract(data, workdir, _RESULT_NAMES)
    if "device-result.json" not in names:
        raise HTTPException(400, {"code": "device_zip_invalid"})
    try:
        res = json.loads((workdir / "device-result.json").read_text(encoding="utf-8"))
    except ValueError:
        raise HTTPException(400, {"code": "device_zip_invalid"}) from None
    return res if isinstance(res, dict) else {}


def resolve(workdir: Path, res: dict) -> None:
    """Hand the result to the waiting runner (in the event loop: futures are not thread-safe)."""
    _waiting_future(workdir).set_result(res)


def fail(workdir: Path, code: str, detail: str = "") -> None:
    fut = _waits.get(workdir.name)
    if fut is None or fut.done():
        raise HTTPException(409, {"code": "device_not_waiting"})
    code = code if re.fullmatch(r"[a-z_]{1,40}", code or "") else "device_failed"
    fut.set_exception(slicer.SliceError(code, (detail or "")[:500]))


# --- Device (the app's built-in backend, local mode only) ----------------------------------------


def device_key() -> str:
    """Key for jobs from the server: derived from the app's start key (the start page computes it
    the same way). So the page from the server doesn't get the key used to sign in locally."""
    return hashlib.sha256(f"plateful-device:{config.LOCAL_KEY}".encode()).hexdigest()


def _cache_dir() -> Path:
    d = config.DATA_DIR / "device" / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_put(cache: Path, data: bytes | None = None, src: Path | None = None) -> None:
    sha = _sha(data) if data is not None else _file_sha(src)
    dest = cache / sha
    if dest.exists():
        dest.touch()
        return
    tmp = cache / f".{uuid.uuid4().hex}"
    if data is not None:
        tmp.write_bytes(data)
    else:
        shutil.copyfile(src, tmp)
    tmp.replace(dest)


def _cache_fill(work: Path) -> None:
    """Keep the big pieces of the package's model files for the next lean package."""
    cache = _cache_dir()
    for p in work.iterdir():
        if not p.is_file() or not _MODEL_NAMES.match(p.name) or p.stat().st_size < REUSE_MIN:
            continue
        if not zipfile.is_zipfile(p):
            _cache_put(cache, src=p)
            continue
        for _name, pieces in _model_pieces(p):
            for piece in pieces:
                if len(piece) >= REUSE_MIN:
                    _cache_put(cache, piece)
    _cache_prune(cache)


def _cache_prune(cache: Path, limit: int = CACHE_MAX) -> None:
    entries = sorted((e.stat().st_mtime, e.stat().st_size, e) for e in cache.iterdir() if e.is_file())
    total = sum(size for _, size, _ in entries)
    for _, size, e in entries:
        if total <= limit:
            break
        e.unlink(missing_ok=True)
        total -= size


def _rebuild(work: Path) -> None:
    """Lean package: put the model files back together from the pieces in the package and in the cache."""
    try:
        spec = json.loads((work / REUSE_MANIFEST).read_text(encoding="utf-8"))
        files = spec["files"]
        assert spec.get("v") == 1 and isinstance(files, list) and all(isinstance(f, dict) for f in files)
        assert all(isinstance(m, dict) for f in files for m in f.get("members") or [])
    except (ValueError, KeyError, TypeError, AssertionError):
        raise HTTPException(400, {"code": "device_zip_invalid"}) from None
    cache = _cache_dir()

    def piece_path(sha) -> Path | None:
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise HTTPException(400, {"code": "device_zip_invalid"})
        for p in (work / f"{sha}.piece", cache / sha):
            if p.exists():
                return p
        return None

    wanted = [
        sha
        for f in files
        for sha in (f.get("pieces") or [s for m in f.get("members") or [] for s in m.get("pieces") or []])
    ]
    missing = [sha for sha in wanted if piece_path(sha) is None]
    if missing:
        raise HTTPException(409, {"code": "device_cache_miss", "detail": f"{len(set(missing))} pieces"})
    for f in files:
        name = f.get("name")
        if not isinstance(name, str) or not _MODEL_NAMES.match(name) or (work / name).exists():
            raise HTTPException(400, {"code": "device_zip_invalid"})
        if "members" not in f:
            with open(work / name, "wb") as out:
                for sha in f["pieces"]:
                    with open(piece_path(sha), "rb") as src:
                        shutil.copyfileobj(src, out)
            continue
        # stored: only Orca reads it, right away and on this device
        with zipfile.ZipFile(work / name, "w", zipfile.ZIP_STORED) as z:
            for m in f["members"]:
                mname = m.get("name")
                if (
                    not isinstance(mname, str)
                    or not mname
                    or len(mname) > 300
                    or mname.startswith("/")
                    or ".." in mname.split("/")
                    or "\\" in mname
                ):
                    raise HTTPException(400, {"code": "device_zip_invalid"})
                with z.open(zipfile.ZipInfo(mname, (1980, 1, 1, 0, 0, 0)), "w", force_zip64=True) as out:
                    for sha in m.get("pieces") or []:
                        with open(piece_path(sha), "rb") as src:
                            shutil.copyfileobj(src, out)
    for sha in set(wanted):
        if (cache / sha).exists():
            (cache / sha).touch()  # recently used: pruned last
    for p in work.glob("*.piece"):
        p.unlink()
    (work / REUSE_MANIFEST).unlink()


# Orca command from the package: only the switches slicer.build_command uses, paths only in the work folder.
# So a package can't make Orca read or write files anywhere else.
_FLAG_VALUE = {
    "--slice": r"\d{1,3}",
    "--arrange": r"[01]",
    "--orient": r"[01]",
    "--export-3mf": r"result\.gcode\.3mf",
    "--outputdir": re.escape(W),
    "--load-settings": None,
    "--load-filaments": None,
}
_FLAGS = {"--allow-newer-file", "--ensure-on-bed"}
_PATH = re.compile(re.escape(W) + r"/[\w .()@+,-]{1,200}")


def _args_ok(args: list[str]) -> bool:
    if len(args) < 3 or args[0] != "--slice" or not _PATH.fullmatch(args[-1]) or ".." in args[-1]:
        return False
    i = 0
    while i < len(args) - 1:
        a = args[i]
        if a in _FLAGS:
            i += 1
            continue
        # every switch needs its value before the input file (the last argument)
        if a not in _FLAG_VALUE or i + 1 >= len(args) - 1:
            return False
        v = args[i + 1]
        pat = _FLAG_VALUE[a]
        if pat is None:
            if not all(_PATH.fullmatch(x) and ".." not in x for x in v.split(";")):
                return False
        elif not re.fullmatch(pat, v):
            return False
        i += 2
    return True


router = APIRouter()

_CORS = {
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, X-Plateful, X-Plateful-Device, X-Plateful-Local",
    "Access-Control-Allow-Private-Network": "true",
    "Access-Control-Max-Age": "600",
}


def _cors(request: Request) -> dict:
    origin = request.headers.get("origin", "")
    return {**_CORS, "Access-Control-Allow-Origin": origin or "*", "Vary": "Origin"} if origin else dict(_CORS)


def _error(status: int, detail, headers: dict) -> Response:
    """Error with CORS headers, otherwise the page only sees "Load failed"."""
    return Response(json.dumps({"detail": detail}), status_code=status, media_type="application/json", headers=headers)


@router.get("/api/slices/{sid}/device-job-lean")
def device_job_lean(sid: int, user: dict = Depends(current_user), conn=Depends(get_db)):
    """Server: the package without the meshes the device already has (job_zip_lean)."""
    from ..printing import _device_slice  # printing imports this module

    return Response(job_zip_lean(_device_slice(conn, sid, user)), media_type="application/zip")


@router.options("/api/device/slice")
def device_preflight(request: Request):
    if not config.LOCAL_KEY:
        raise HTTPException(404)
    return Response(status_code=204, headers=_cors(request))


@router.get("/api/device/info")
def device_info(request: Request):
    """For the web app: is a device running here, and which Orca version does it have?"""
    if not config.LOCAL_KEY:
        raise HTTPException(404)
    return Response(
        json.dumps({"ok": True, "engine": slicer.engine_info()}), media_type="application/json", headers=_cors(request)
    )


@router.post("/api/device/slice")
async def device_slice(request: Request):
    if not config.LOCAL_KEY:
        raise HTTPException(404)
    headers = _cors(request)
    # device key (web app directly, Android) or start key (the desktop app passes it on, local.rs)
    if not (
        hmac.compare_digest(request.headers.get("x-plateful-device", ""), device_key())
        or hmac.compare_digest(request.headers.get("x-plateful-local", ""), config.LOCAL_KEY)
    ):
        return Response(
            json.dumps({"detail": {"code": "device_key_invalid"}}),
            status_code=403,
            media_type="application/json",
            headers=headers,
        )
    if not Path(config.ORCA_BIN).exists():
        return Response(
            json.dumps({"detail": {"code": "device_engine_missing"}}),
            status_code=503,
            media_type="application/json",
            headers=headers,
        )
    data = await request.body()
    if len(data) > MAX_ZIP:
        return _error(413, {"code": "device_zip_too_big"}, headers)
    work = config.DATA_DIR / "device" / uuid.uuid4().hex
    work.mkdir(parents=True)
    try:
        names = await asyncio.to_thread(
            _extract,
            data,
            work,
            re.compile(
                r"^(device\.json|"
                + re.escape(REUSE_MANIFEST)
                + "|"
                + _PIECE_NAME.pattern[1:-1]
                + "|"
                + _JOB_NAMES.pattern[1:-1]
                + r")$"
            ),
        )
        if REUSE_MANIFEST in names:
            await asyncio.to_thread(_rebuild, work)
        else:
            try:
                await asyncio.to_thread(_cache_fill, work)
            except OSError:
                log.warning("Device cache not filled", exc_info=True)
        spec = json.loads((work / "device.json").read_text(encoding="utf-8"))
        raw = [str(a) for a in spec.get("args", [])]
        if not _args_ok(raw):
            raise HTTPException(400, {"code": "device_zip_invalid"})
        args = [a.replace(W, str(work)) for a in raw]
        plate = int(spec.get("plate") or 1)
        async with slicer.semaphore():
            t0 = time.monotonic()
            code, logtext, cmd = await slicer.execute([*config.ORCA_PREFIX, config.ORCA_BIN, *args], work, plate)
            secs = round(time.monotonic() - t0, 1)
        (work / "device-result.json").write_text(
            json.dumps({"code": code, "log": logtext[-200_000:], "slice": cmd[cmd.index("--slice") + 1], "secs": secs}),
            encoding="utf-8",
        )
        return Response(await asyncio.to_thread(_result_zip, work), media_type="application/zip", headers=headers)
    except slicer.SliceError as e:
        return _error(500, {"code": e.code, "detail": e.detail[:300]}, headers)
    except HTTPException as e:
        return _error(e.status_code, e.detail, headers)
    except Exception as e:  # noqa: BLE001 – the page should see the reason, not just a CORS error
        log.exception("Slicing on the device failed")
        return _error(500, {"code": "device_failed", "detail": f"{type(e).__name__}: {e}"[:300]}, headers)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _result_zip(work: Path) -> bytes:
    """The device's answer: result 3MF, result.json and device-result.json as a zip."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for name in ("result.gcode.3mf", "result.json", "device-result.json"):
            if (work / name).exists():
                # the 3MF is already packed
                z.write(work / name, name, zipfile.ZIP_STORED if name.endswith(".3mf") else None)
    return buf.getvalue()
