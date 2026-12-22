"""Look at the first layer (B7): after layer 1 a notification "First layer done: this is how it looks" with a camera
frame; the printer page shows it next to three comparison pictures (too high / good / too low).

Never automatic: off by default. The account setting `first_layer` switches it on for that account's prints; per
print the printer page switches it on or off while it runs (job option `first_layer`, wins over the setting) until
the first layer is done. Only prints started through Plateful, once per print.

The moment: the printer reports layer 2 (or a little later, e.g. after a restart of Plateful) while printing.
Klipper reports the layer only if the G-code sets it (Orca does: SET_PRINT_STATS_INFO), Bambu always.
The frame is kept for FRAME_DAYS under DATA_DIR/firstlayer/<job>.jpg, next to <job>.json (taken, with or without a
picture); the notification carries it as a signed, time-limited URL like the failure detection's hits.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from . import config, db, detect, push
from .auth import current_user
from .db import row, rows
from .live import hub
from .printers.manager import manager
from .settings_schema import load_settings

log = logging.getLogger("plateful.firstlayer")
router = APIRouter(prefix="/api", tags=["firstlayer"])

TRIGGER_LAYER = 2  # layer 1 is done when the printer starts layer 2
LATEST_LAYER = 4  # missed the change (restart, slow updates): still report up to here, later it's pointless
FRAME_DAYS = 3
SIG_TTL = FRAME_DAYS * 86400
_taken: set[int] = set()  # jobs reported since the start (the .json file covers restarts)


def frames_dir():
    return config.DATA_DIR / "firstlayer"


def _sig(job: int, exp: int) -> str:
    return hmac.new(detect._key(), f"firstlayer.{job}.{exp}".encode(), hashlib.sha256).hexdigest()[:32]


def image_url(job: int, now: float | None = None) -> str:
    """URL of the job's first-layer frame that loads without sign-in for SIG_TTL (notifications, the web app)."""
    exp = int((now or time.time()) + SIG_TTL)
    return f"/api/firstlayer/{job}.jpg?exp={exp}&sig={_sig(job, exp)}"


def check_sig(job: int, exp: int, sig: str, now: float | None = None) -> bool:
    return exp >= (now or time.time()) and hmac.compare_digest(_sig(job, exp), sig or "")


def _stem(remote: str) -> str:
    return remote.rsplit("/", 1)[-1].removesuffix(".gcode.3mf").removesuffix(".gcode")


def wanted(job: dict) -> bool:
    """Look at this job's first layer? Job option if set, else the account setting of the one who started it."""
    opt = json.loads(job.get("options") or "{}").get("first_layer")
    if opt is not None:
        return bool(opt)
    return load_settings(job.get("user_settings"))["first_layer"]


def running_job(conn, printer_id: int, state: dict) -> dict | None:
    """Our job the printer is running (with the account settings of the one who started it)."""
    hay = f"{state.get('job_file') or ''} {state.get('job_name') or ''}"
    for j in rows(
        conn.execute(
            "SELECT j.*, u.settings AS user_settings FROM jobs j LEFT JOIN users u ON u.id = j.user_id "
            "WHERE j.printer_id = ? AND j.status = 'printing' ORDER BY j.id DESC",
            (printer_id,),
        )
    ):
        stem = _stem(j.get("remote_file") or "")
        if stem and stem in hay:
            return j
    return None


def watched_job(conn, printer_id: int, state: dict) -> dict | None:
    """Our running job on this printer with the first-layer look switched on."""
    j = running_job(conn, printer_id, state)
    return j if j and wanted(j) else None


def is_first_layer_done(prev: dict, cur: dict) -> bool:
    if cur.get("status") != "printing":
        return False
    layer, was = cur.get("layer") or 0, prev.get("layer") or 0
    return TRIGGER_LAYER <= layer <= LATEST_LAYER and was < TRIGGER_LAYER


def _meta_file(job: int):
    return frames_dir() / f"{job}.json"


def taken(job: int) -> dict | None:
    try:
        return json.loads(_meta_file(job).read_text())
    except (OSError, ValueError):
        return None


def keep(job: int, printer_id: int, jpg: bytes | None, now: float | None = None) -> dict:
    """Keep the frame (if any) and the note that the first layer was reported."""
    meta = {"job_id": job, "printer_id": printer_id, "at": int(now or time.time()), "image": bool(jpg)}
    d = frames_dir()
    d.mkdir(parents=True, exist_ok=True)
    if jpg:
        (d / f"{job}.jpg").write_bytes(jpg)
    _meta_file(job).write_text(json.dumps(meta))
    return meta


def cleanup(now: float | None = None) -> int:
    """Delete frames and notes older than FRAME_DAYS. Returns the number of files deleted."""
    limit = (now or time.time()) - FRAME_DAYS * 86400
    gone = 0
    d = frames_dir()
    if not d.is_dir():
        return 0
    for f in d.iterdir():
        try:
            if f.stat().st_mtime < limit:
                f.unlink()
                gone += 1
        except OSError:
            pass
    return gone


def notice_text(has_image: bool) -> str:
    if has_image:
        return "So sieht sie aus. Antippen, um sie mit den Beispielen zu vergleichen."
    return "Schau sie dir am Drucker an. Antippen, um sie mit den Beispielen zu vergleichen."


async def report(printer_id: int, job: dict) -> dict:
    """Frame from the printer's camera (if there is one), keep it, tell the web app and the one who started it."""
    jid = job["id"]
    _taken.add(jid)
    try:
        jpg = await detect.snapshot(printer_id)
    except Exception:  # noqa: BLE001 – without a picture the notification still helps
        log.exception("First layer: frame of printer %s", printer_id)
        jpg = None
    try:
        meta = keep(jid, printer_id, jpg)
        cleanup()
    except OSError as e:
        log.warning("First layer: keeping frame of job %s: %s", jid, e)
        meta = {"job_id": jid, "printer_id": printer_id, "at": int(time.time()), "image": False}
    await hub.broadcast({"type": "first_layer", "printer_id": printer_id, "job_id": jid})
    await push.notify_printer(
        "first_layer",
        printer_id,
        "Erste Schicht fertig",
        notice_text(meta["image"]),
        url=f"#/printer/{printer_id}?firstlayer={jid}",
        user_id=job["user_id"],
        image=image_url(jid) if meta["image"] else None,
    )
    return meta


async def on_printer_change(printer_id: int, prev: dict, cur: dict) -> None:
    if not is_first_layer_done(prev, cur):
        return
    conn = db.connect()
    try:
        job = watched_job(conn, printer_id, cur)
    finally:
        conn.close()
    if not job or job["id"] in _taken or taken(job["id"]):
        return
    await report(printer_id, job)


manager.listeners.append(on_printer_change)


# --- API ------------------------------------------------------------------------------


def public(meta: dict | None) -> dict | None:
    if not meta:
        return None
    return {
        "job_id": meta["job_id"],
        "at": meta["at"],
        "image_url": image_url(meta["job_id"]) if meta.get("image") else None,
    }


BUSY = ("printing", "paused")


@router.get("/printers/{printer_id}/firstlayer")
def get_first_layer(printer_id: int, user: dict = Depends(current_user)):
    """The running print's first-layer look: job_id (null without our print), on (switched on), shot (frame
    {job_id, at, image_url} once taken, else null), open (the first layer is still printing: switching counts)."""
    if printer_id not in manager.rows:
        raise HTTPException(404, {"code": "printer_not_found"})
    a = manager.adapters.get(printer_id)
    state = a.state if a else {}
    conn = db.connect()
    try:
        job = running_job(conn, printer_id, state) if state.get("status") in BUSY else None
    finally:
        conn.close()
    shot = public(taken(job["id"])) if job else None
    return {
        "job_id": job["id"] if job else None,
        "on": bool(job) and wanted(job),
        "shot": shot,
        "open": bool(job) and not shot and (state.get("layer") or 0) < TRIGGER_LAYER,
    }


class SwitchIn(BaseModel):
    on: bool


@router.put("/jobs/{job_id}/firstlayer")
def switch(job_id: int, body: SwitchIn, user: dict = Depends(current_user)):
    """Switch the first-layer look on or off for one print (job option, wins over the account setting)."""
    conn = db.connect()
    try:
        j = row(conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)))
        if not j:
            raise HTTPException(404, {"code": "job_not_found"})
        opts = {**json.loads(j["options"] or "{}"), "first_layer": body.on}
        conn.execute("UPDATE jobs SET options = ? WHERE id = ?", (json.dumps(opts), job_id))
        conn.commit()
    finally:
        conn.close()
    return {"job_id": job_id, "on": body.on}


@router.get("/firstlayer/{job}.jpg")
def frame(job: int, exp: int = 0, sig: str = ""):
    # without sign-in (notification pictures): only with a valid, unexpired signature
    if not check_sig(job, exp, sig):
        raise HTTPException(403, {"code": "firstlayer_link_invalid"})
    try:
        data = (frames_dir() / f"{job}.jpg").read_bytes()
    except OSError:
        raise HTTPException(404) from None
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})
