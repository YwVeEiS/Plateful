"""Slicen auf dem Gerät des Nutzers (Desktop- und Android-App), während alles andere über den Server läuft.

Ablauf:
1. Der Server bereitet den Auftrag vor wie immer (slicer.build_command: Profile, Projekt, Befehl), startet Orca
   aber nicht, sondern setzt den Slice auf „device“ und wartet (runner).
2. Die WebApp in der App holt das Paket (job_zip), gibt es dem eingebauten Backend der App auf 127.0.0.1
   (POST /api/device/slice, geschützt mit dem Geräteschlüssel) und lädt dessen Ergebnis zum Server hoch.
3. Der Server übernimmt das Ergebnis (accept) und wertet es aus wie einen eigenen Lauf (slicer.collect).

Im Paket stehen Pfade als {W} (Arbeitsordner); Orca wählt jede Seite selbst. Das Gerät führt nur Orca aus,
mit denselben Wiederholungen wie der Server (slicer.execute).
"""
from __future__ import annotations

import asyncio
import logging
import hashlib
import hmac
import io
import json
import re
import shutil
import time
import uuid
import zipfile
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response

from .. import config
from . import slicer

DEVICE_TIMEOUT = 900          # so lange wartet der Server auf das Gerät
MAX_ZIP = 1024 * 1024 * 1024  # 1 GB
W = "{W}"

# Dateien, die das Gerät zurückschicken darf (flach, ohne Unterordner)
_RESULT_NAMES = re.compile(r"^(result\.gcode\.3mf|result\.json|device-result\.json)$")
# Dateien, die im Paket des Servers stehen dürfen
_JOB_NAMES = re.compile(r"^[\w .()@+,-]{1,200}\.(json|3mf|stl|obj|step|stp)$")

log = logging.getLogger(__name__)

_waits: dict[str, asyncio.Future] = {}


# --- Server -----------------------------------------------------------------------------------------

def runner(set_slice):
    """Ausführer für slicer.run: Auftrag fürs Gerät bereitlegen und auf das Ergebnis warten."""
    async def run(job: slicer.SliceJob, cmd: list[str]):
        w = job.workdir
        start = cmd.index("--slice")  # davor stehen Orca und ggf. ein Loader des Servers (ORCA_PREFIX)
        args = [a.replace(str(w), W) for a in cmd[start:]]
        (w / "device.json").write_text(json.dumps({"args": args, "plate": job.plate}), encoding="utf-8")
        fut = asyncio.get_running_loop().create_future()
        _waits[w.name] = fut
        try:
            await set_slice(int(w.name), status="device")
            res = await asyncio.wait_for(fut, DEVICE_TIMEOUT)
        except asyncio.TimeoutError:
            raise slicer.SliceError("device_timeout") from None
        finally:
            _waits.pop(w.name, None)
        # das Gerät darf nur die Platte wählen (Wiederholung mit nur der gewünschten Platte), sonst nichts
        sl = str(res.get("slice", "0"))
        if sl not in ("0", str(job.plate)):
            sl = "0"
        final = [*cmd[:start + 1], sl, *cmd[start + 2:]]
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
    """Ergebnis des Geräts übernehmen; der wartende runner wertet es aus."""
    fut = _waits.get(workdir.name)
    if fut is None or fut.done():
        raise HTTPException(409, {"code": "device_not_waiting"})
    names = _extract(data, workdir, _RESULT_NAMES)
    if "device-result.json" not in names:
        raise HTTPException(400, {"code": "device_zip_invalid"})
    try:
        res = json.loads((workdir / "device-result.json").read_text(encoding="utf-8"))
    except ValueError:
        raise HTTPException(400, {"code": "device_zip_invalid"}) from None
    fut.set_result(res if isinstance(res, dict) else {})


def fail(workdir: Path, code: str, detail: str = "") -> None:
    fut = _waits.get(workdir.name)
    if fut is None or fut.done():
        raise HTTPException(409, {"code": "device_not_waiting"})
    code = code if re.fullmatch(r"[a-z_]{1,40}", code or "") else "device_failed"
    fut.set_exception(slicer.SliceError(code, (detail or "")[:500]))


# --- Gerät (eingebautes Backend der App, nur im lokalen Modus) ----------------------------------------

def device_key() -> str:
    """Schlüssel für Aufträge vom Server: aus dem Startschlüssel der App abgeleitet (die Startseite rechnet ihn
    genauso aus). So bekommt die Seite vom Server nicht den Schlüssel, mit dem man sich lokal anmeldet."""
    return hashlib.sha256(f"plateful-device:{config.LOCAL_KEY}".encode()).hexdigest()


# Orca-Befehl aus dem Paket: nur die Schalter, die slicer.build_command benutzt, Pfade nur im Arbeitsordner.
# So kann ein Paket Orca nirgends sonst Dateien lesen oder schreiben lassen.
_FLAG_VALUE = {"--slice": r"\d{1,3}", "--arrange": r"[01]", "--orient": r"[01]", "--export-3mf": r"result\.gcode\.3mf",
               "--outputdir": re.escape(W), "--load-settings": None, "--load-filaments": None}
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
        # jeder Schalter braucht seinen Wert vor der Eingabedatei (dem letzten Argument)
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
    """Fehler mit CORS-Kopfzeilen, sonst sieht die Seite nur „Load failed“."""
    return Response(json.dumps({"detail": detail}), status_code=status, media_type="application/json", headers=headers)


@router.options("/api/device/slice")
def device_preflight(request: Request):
    if not config.LOCAL_KEY:
        raise HTTPException(404)
    return Response(status_code=204, headers=_cors(request))


@router.get("/api/device/info")
def device_info(request: Request):
    """Für die WebApp: läuft hier ein Gerät, und welche Orca-Version hat es?"""
    if not config.LOCAL_KEY:
        raise HTTPException(404)
    return Response(json.dumps({"ok": True, "engine": slicer.engine_info()}), media_type="application/json",
                    headers=_cors(request))


@router.post("/api/device/slice")
async def device_slice(request: Request):
    if not config.LOCAL_KEY:
        raise HTTPException(404)
    headers = _cors(request)
    # Geräteschlüssel (WebApp direkt, Android) oder Startschlüssel (die Desktop-App reicht weiter, local.rs)
    if not (hmac.compare_digest(request.headers.get("x-plateful-device", ""), device_key())
            or hmac.compare_digest(request.headers.get("x-plateful-local", ""), config.LOCAL_KEY)):
        return Response(json.dumps({"detail": {"code": "device_key_invalid"}}), status_code=403,
                        media_type="application/json", headers=headers)
    if not Path(config.ORCA_BIN).exists():
        return Response(json.dumps({"detail": {"code": "device_engine_missing"}}), status_code=503,
                        media_type="application/json", headers=headers)
    data = await request.body()
    if len(data) > MAX_ZIP:
        return _error(413, {"code": "device_zip_too_big"}, headers)
    work = config.DATA_DIR / "device" / uuid.uuid4().hex
    work.mkdir(parents=True)
    try:
        _extract(data, work, re.compile(r"^(device\.json|" + _JOB_NAMES.pattern[1:-1] + r")$"))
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
        (work / "device-result.json").write_text(json.dumps(
            {"code": code, "log": logtext[-200_000:], "slice": cmd[cmd.index("--slice") + 1], "secs": secs}), encoding="utf-8")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for name in ("result.gcode.3mf", "result.json", "device-result.json"):
                if (work / name).exists():
                    # die 3MF ist schon gepackt
                    z.write(work / name, name, zipfile.ZIP_STORED if name.endswith(".3mf") else None)
        return Response(buf.getvalue(), media_type="application/zip", headers=headers)
    except slicer.SliceError as e:
        return _error(500, {"code": e.code, "detail": e.detail[:300]}, headers)
    except HTTPException as e:
        return _error(e.status_code, e.detail, headers)
    except Exception as e:  # noqa: BLE001 – die Seite soll den Grund sehen, nicht nur einen CORS-Fehler
        log.exception("Slicen auf dem Gerät gescheitert")
        return _error(500, {"code": "device_failed", "detail": f"{type(e).__name__}: {e}"[:300]}, headers)
    finally:
        shutil.rmtree(work, ignore_errors=True)
