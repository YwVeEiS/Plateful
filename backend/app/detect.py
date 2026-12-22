"""Failure detection ("spaghetti detection") with the Obico ML API (self-hosted, e.g. container
`thespaghettidetective/ml_api`).

The ML API fetches the frame itself by URL: `GET <url>/p/?img=<frame URL>` (optional `Authorization: Bearer <token>`),
answer `{"detections": [[name, confidence, [x, y, w, h]], …]}`, health at `GET <url>/hc/`.
So Plateful briefly provides each camera frame under a one-time address (`/api/detect/frame/<token>.jpg`).

Scoring simplified as in Obico: sum of the confidences per frame, smoothed (EWMA). Above the warning threshold
a notification goes out (once per print), above the pause threshold the print is paused if the printer is set to.
The first minutes of a print don't count (first layer, camera settling).

Each hit (warning or pause) keeps its frame under DATA_DIR/detect/<printer>/<id>.jpg (30 days, at most 500 MB) and a
row in `detections`. The notification carries the frame as a signed, time-limited URL (loads without a cookie, e.g.
in the Android notification) and buttons "resume (false alarm)" / "cancel". A false alarm raises the thresholds one
step for the rest of that print.
"""

import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import socket
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from . import config as appconfig
from . import db, net, push
from .auth import admin_user, current_user
from .background import LogThrottle
from .cameras import CameraError, relay
from .live import hub
from .printers.base import PrinterError
from .printers.manager import manager

log = logging.getLogger("plateful.detect")
_errors = LogThrottle(log)
router = APIRouter(prefix="/api")

INTERVAL = 20  # seconds between two frames per printer
WARMUP = 180  # seconds after the print start without scoring
ALPHA = 0.3  # smoothing
FRAME_TTL = 60  # how long a provided frame can be fetched
ML_TIMEOUT = 30.0  # seconds per request to the ML API
SENSITIVITY = {  # (warn, pause) for the smoothed sum of the confidences
    "low": (0.6, 0.95),
    "normal": (0.4, 0.7),
    "high": (0.25, 0.5),
}
ORDER = ("high", "normal", "low")  # each false alarm moves one step to the right
RELAX = 1.4  # beyond "low": thresholds × 1.4 per further false alarm
PORT = 8321
HIT_DAYS = 30  # hits (frame and row) are kept this long
HIT_MAX_BYTES = 500 * 1024 * 1024
SIG_TTL = 3 * 86400  # signed frame URLs (notifications) are valid this long
SAMPLE = Path(__file__).parent / "assets" / "detect-sample.jpg"  # hit 0: picture of the test notification

_frames: dict[str, tuple[float, bytes]] = {}


@dataclass
class Watch:
    """State per printer during a print."""

    job: str | None = None
    since: float = 0.0
    ewm: float = 0.0
    last: float = 0.0  # last sum
    at: float = 0.0  # time of the last scoring
    frames: int = 0
    warned: bool = False
    paused: bool = False
    error: str | None = None
    boxes: list = field(default_factory=list)
    relax: int = 0  # false alarms in this print (thresholds one step higher each)
    hit: int | None = None  # latest detection of this print (banner on the printer page)


watches: dict[int, Watch] = {}


def lan_ip() -> str:
    """Own address in the LAN (for the frame URL the ML API fetches). Nothing is sent."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def config(conn=None) -> dict:
    own = conn is None
    conn = conn or db.connect()
    try:
        s = db.get_app_settings(conn)
    finally:
        if own:
            conn.close()
    return {
        "url": (s.get("detect_url") or "").rstrip("/"),
        "token": s.get("detect_token") or "",
        "base": (s.get("detect_base") or "").rstrip("/") or f"http://{lan_ip()}:{PORT}",
    }


def printer_cfg(printer_id: int) -> dict:
    d = ((manager.rows.get(printer_id) or {}).get("settings") or {}).get("detect") or {}
    return {
        "on": bool(d.get("on")),
        "action": d.get("action") if d.get("action") in ("notify", "pause") else "notify",
        "sensitivity": d.get("sensitivity") if d.get("sensitivity") in SENSITIVITY else "normal",
    }


def thresholds(sensitivity: str, relax: int = 0) -> tuple[float, float]:
    """(warn, pause) for a sensitivity, `relax` steps more relaxed (false alarms in this print)."""
    i = ORDER.index(sensitivity if sensitivity in SENSITIVITY else "normal") + max(relax, 0)
    if i < len(ORDER):
        return SENSITIVITY[ORDER[i]]
    warn, pause = SENSITIVITY[ORDER[-1]]
    f = RELAX ** (i - len(ORDER) + 1)
    return round(warn * f, 3), round(pause * f, 3)


# --- Hits: frame archive and signed URLs ---------------------------------------------------


def hits_dir():
    return appconfig.DATA_DIR / "detect"


def _key() -> bytes:
    """Secret for signing frame URLs, created once in DATA_DIR."""
    f = appconfig.DATA_DIR / "detect.key"
    try:
        k = f.read_bytes()
        if len(k) >= 32:
            return k
    except OSError:
        pass
    k = secrets.token_bytes(32)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(k)
    os.chmod(f, 0o600)
    return k


def _sig(hit: str, exp: int) -> str:
    return hmac.new(_key(), f"{hit}.{exp}".encode(), hashlib.sha256).hexdigest()[:32]


def image_url(hit: int | str, now: float | None = None) -> str:
    """URL of a hit's frame that loads without sign-in for SIG_TTL (notifications)."""
    exp = int((now or time.time()) + SIG_TTL)
    return f"/api/detect/hits/{hit}.jpg?exp={exp}&sig={_sig(str(hit), exp)}"


push.sample_image = lambda: image_url(0)


def check_sig(hit: str, exp: int, sig: str, now: float | None = None) -> bool:
    return exp >= (now or time.time()) and hmac.compare_digest(_sig(hit, exp), sig or "")


def _current_job(conn, printer_id: int) -> int | None:
    r = conn.execute(
        "SELECT id FROM jobs WHERE printer_id = ? AND status = 'printing' ORDER BY id DESC LIMIT 1", (printer_id,)
    ).fetchone()
    return r["id"] if r else None


def save_hit(printer_id: int, w: Watch, action: str, jpg: bytes | None) -> int | None:
    """Keep a hit (row and frame). Returns its id, None if that went wrong (the notification goes out anyway)."""
    conn = db.connect()
    try:
        hid = conn.execute(
            "INSERT INTO detections(printer_id, job_id, score, boxes, action) VALUES (?,?,?,?,?)",
            (printer_id, _current_job(conn, printer_id), round(w.ewm, 3), json.dumps(w.boxes), action),
        ).lastrowid
        if jpg:
            d = hits_dir() / str(printer_id)
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{hid}.jpg").write_bytes(jpg)
            conn.execute("UPDATE detections SET image = ? WHERE id = ?", (f"{printer_id}/{hid}.jpg", hid))
        conn.commit()
    except (OSError, sqlite3.Error) as e:  # a full disk must not stop the pause/notification
        log.warning("Keeping detection of printer %s: %s", printer_id, e)
        return None
    finally:
        conn.close()
    try:
        cleanup()
    except Exception:  # noqa: BLE001 – housekeeping must not lose the detection just kept
        log.exception("Cleaning up detections")
    return hid


def cleanup(now: float | None = None, max_bytes: int | None = None) -> int:
    """Delete hits older than HIT_DAYS; above max_bytes, delete the oldest frames (the rows stay). Returns the
    number of frames deleted."""
    now = now or time.time()
    max_bytes = HIT_MAX_BYTES if max_bytes is None else max_bytes
    base = hits_dir()
    gone = 0
    conn = db.connect()
    try:
        cutoff = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now - HIT_DAYS * 86400))
        for r in conn.execute("SELECT id, image FROM detections WHERE created_at < ?", (cutoff,)).fetchall():
            if r["image"]:
                (base / r["image"]).unlink(missing_ok=True)
                gone += 1
        conn.execute("DELETE FROM detections WHERE created_at < ?", (cutoff,))
        rows_ = conn.execute("SELECT id, image FROM detections WHERE image IS NOT NULL ORDER BY id").fetchall()
        sizes = []
        for r in rows_:
            try:
                sizes.append((r["id"], r["image"], (base / r["image"]).stat().st_size))
            except OSError:
                sizes.append((r["id"], r["image"], 0))
        total = sum(x[2] for x in sizes)
        for hid, img, size in sizes:
            if total <= max_bytes:
                break
            (base / img).unlink(missing_ok=True)
            conn.execute("UPDATE detections SET image = NULL WHERE id = ?", (hid,))
            total -= size
            gone += 1
        conn.commit()
    finally:
        conn.close()
    return gone


def hit_public(r) -> dict:
    return {
        "id": r["id"],
        "printer_id": r["printer_id"],
        "job_id": r["job_id"],
        "score": r["score"],
        "boxes": json.loads(r["boxes"] or "[]"),
        "action": r["action"],
        "feedback": r["feedback"],
        "created_at": r["created_at"],
        "image_url": image_url(r["id"]) if r["image"] else None,
    }


def actions(hid: int, paused: bool) -> list[dict]:
    """Buttons of a hit's notification: each one is a POST the service worker / the Android app sends."""
    post = f"/api/detections/{hid}/feedback"
    if paused:
        return [
            {
                "action": "resume",
                "title": "Weiterdrucken (Fehlalarm)",
                "post": post,
                "body": {"feedback": "false", "then": "resume"},
            },
            {"action": "cancel", "title": "Abbrechen", "post": post, "body": {"feedback": "real", "then": "cancel"}},
        ]
    return [
        {"action": "pause", "title": "Pausieren", "post": post, "body": {"then": "pause"}},
        {"action": "false", "title": "Fehlalarm", "post": post, "body": {"feedback": "false"}},
    ]


def offer_frame(jpg: bytes) -> str:
    now = time.time()
    for k in [k for k, (t, _) in _frames.items() if now - t > FRAME_TTL]:
        _frames.pop(k, None)
    tok = secrets.token_urlsafe(18)
    _frames[tok] = (now, jpg)
    return tok


def score(detections) -> tuple[float, list]:
    total = 0.0
    boxes = []
    for d in detections or []:
        try:
            conf = float(d[1])
            box = [float(v) for v in d[2]][:4]
        except (TypeError, ValueError, IndexError):
            continue
        if 0 <= conf <= 1:
            total += conf
            boxes.append({"conf": round(conf, 3), "box": box})
    return total, boxes


async def ask_ml(cfg: dict, jpg: bytes) -> list:
    tok = offer_frame(jpg)
    img = f"{cfg['base']}/api/detect/frame/{tok}.jpg"
    headers = {"Authorization": f"Bearer {cfg['token']}"} if cfg["token"] else {}
    try:
        r = await net.client().get(f"{cfg['url']}/p/?img={quote(img, safe='')}", headers=headers, timeout=ML_TIMEOUT)
        r.raise_for_status()
        return r.json().get("detections") or []
    finally:
        _frames.pop(tok, None)


async def snapshot(printer_id: int) -> bytes | None:
    for cam in manager.cameras(printer_id):
        src = manager.camera_source(printer_id, cam["id"])
        if not src:
            continue
        try:
            return await relay.feed(f"{printer_id}/{cam['id']}", src).snapshot()
        except CameraError:
            continue
    return None


async def announce(printer_id: int) -> None:
    """Live event: a hit of this printer came or was answered (the web app reloads its banner instead of polling)."""
    await hub.broadcast({"type": "detection", "printer_id": printer_id})


async def check(printer_id: int, cfg: dict, ask=ask_ml, now: float | None = None) -> Watch | None:
    """One pass for one printer. Returns the state (None = not monitored)."""
    now = now or time.time()
    a = manager.adapters.get(printer_id)
    pc = printer_cfg(printer_id)
    st = a.state if a else {}
    if not a or not pc["on"] or st.get("status") != "printing":
        if st.get("status") not in ("printing", "paused"):
            watches.pop(printer_id, None)
        return watches.get(printer_id)
    job = st.get("job_file") or st.get("job_name") or "?"
    w = watches.get(printer_id)
    if not w or w.job != job:
        w = watches[printer_id] = Watch(job=job, since=now)
    if now - w.since < WARMUP or now - w.at < INTERVAL - 1:
        return w
    jpg = await snapshot(printer_id)
    w.at = now
    if not jpg:
        w.error = "no_camera"
        return w
    try:
        dets = await ask(cfg, jpg)
    except (httpx.HTTPError, ValueError) as e:
        w.error = "ml_unreachable"
        log.info("ML API for printer %s: %s", printer_id, e)
        return w
    w.error = None
    w.last, w.boxes = score(dets)
    w.ewm = w.last if not w.frames else ALPHA * w.last + (1 - ALPHA) * w.ewm
    w.frames += 1
    warn, pause = thresholds(pc["sensitivity"], w.relax)
    if w.frames < 3:
        return w
    name = (manager.rows.get(printer_id) or {}).get("name") or "Drucker"
    url = f"#/printer/{printer_id}"
    tag = f"detect-{printer_id}"
    if pc["action"] == "pause" and w.ewm >= pause and not w.paused:
        w.paused = True
        w.warned = True
        push.manual_pause[printer_id] = now  # no second "paused" notification
        try:
            await a.command("pause")
            failed = None
        except PrinterError as e:
            failed = e
        hid = w.hit = save_hit(printer_id, w, "warn" if failed else "pause", jpg)
        await announce(printer_id)
        extra = {"image": image_url(hid), "actions": actions(hid, paused=not failed)} if hid else {}
        if not failed:
            await push.notify(
                "problem",
                f"{name}: pausiert – sieht nach Spaghetti aus",
                "Die Fehlererkennung hat den Druck angehalten. War es ein Fehlalarm, druck einfach weiter.",
                url,
                tag,
                **extra,
            )
        else:
            await push.notify(
                "problem",
                f"{name}: Druck sieht schief aus",
                f"Pausieren ging nicht ({failed}). Bitte nachsehen.",
                url,
                tag,
                **extra,
            )
    elif w.ewm >= warn and not w.warned:
        w.warned = True
        hid = w.hit = save_hit(printer_id, w, "warn", jpg)
        await announce(printer_id)
        extra = {"image": image_url(hid), "actions": actions(hid, paused=False)} if hid else {}
        await push.notify(
            "problem",
            f"{name}: Druck sieht schief aus",
            "Die Fehlererkennung sieht etwas, das nach Spaghetti aussieht. Bitte nachsehen.",
            url,
            tag,
            **extra,
        )
    return w


def public(printer_id: int) -> dict:
    pc = printer_cfg(printer_id)
    w = watches.get(printer_id)
    out = {**pc, "active": bool(w)}
    if w:
        warn, pause = thresholds(pc["sensitivity"], w.relax)
        level = "ok" if w.ewm < warn else ("warn" if w.ewm < pause else "bad")
        out.update(
            {
                "level": level if w.frames >= 3 else "learning",
                "score": round(w.ewm, 3),
                "frames": w.frames,
                "checked": w.at or None,
                "error": w.error,
                "paused": w.paused,
                "relaxed": w.relax,
            }
        )
        if w.hit:
            conn = db.connect()
            try:
                r = conn.execute("SELECT * FROM detections WHERE id = ? AND feedback IS NULL", (w.hit,)).fetchone()
            finally:
                conn.close()
            if r:
                out["hit"] = hit_public(r)
    return out


async def loop() -> None:
    tidy = 0.0
    while True:
        await asyncio.sleep(5)
        if time.time() - tidy > 6 * 3600:
            tidy = time.time()
            try:
                await asyncio.to_thread(cleanup)
            except Exception:  # noqa: BLE001 – loop boundary: the loop must not die
                _errors.exception("cleanup", "Cleaning up detections")
        try:
            cfg = config()
            if not cfg["url"]:
                continue
            for pid in list(manager.adapters):
                try:
                    await check(pid, cfg)
                except Exception:  # noqa: BLE001 – loop boundary: one printer must not stop the others
                    _errors.exception(f"printer:{pid}", "Failure detection printer %s", pid)
        except Exception:  # noqa: BLE001 – loop boundary: the loop must not die
            _errors.exception("loop", "Failure detection")


# --- API ------------------------------------------------------------------------------


@router.get("/detect/frame/{tok}.jpg")
def frame(tok: str):
    # without sign-in: the ML API fetches the frame; the token is random and only valid briefly
    item = _frames.get(tok)
    if not item or time.time() - item[0] > FRAME_TTL:
        raise HTTPException(404)
    return Response(item[1], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/detect/hits/{hit}.jpg")
def hit_image(hit: int, exp: int = 0, sig: str = ""):
    # without sign-in (notification pictures): only with a valid, unexpired signature
    if not check_sig(str(hit), exp, sig):
        raise HTTPException(403, {"code": "detect_link_invalid"})
    if hit == 0:
        f = SAMPLE
    else:
        conn = db.connect()
        try:
            r = conn.execute("SELECT image FROM detections WHERE id = ?", (hit,)).fetchone()
        finally:
            conn.close()
        if not r or not r["image"]:
            raise HTTPException(404)
        f = hits_dir() / r["image"]
    try:
        data = f.read_bytes()
    except OSError:
        raise HTTPException(404) from None
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/printers/{printer_id}/detections")
def list_detections(printer_id: int, limit: int = 30, user: dict = Depends(current_user)):
    if printer_id not in manager.rows:
        raise HTTPException(404, {"code": "printer_not_found"})
    conn = db.connect()
    try:
        items = conn.execute(
            "SELECT * FROM detections WHERE printer_id = ? ORDER BY id DESC LIMIT ?",
            (printer_id, max(1, min(limit, 100))),
        ).fetchall()
    finally:
        conn.close()
    return {"detections": [hit_public(r) for r in items]}


class FeedbackIn(BaseModel):
    feedback: str | None = None  # "real" | "false"
    then: str | None = None  # "resume" | "pause" | "cancel"


@router.post("/detections/{hit}/feedback")
async def feedback(hit: int, body: FeedbackIn, user: dict = Depends(current_user)):
    """Answer to a hit: real or false alarm, optionally resume / pause / cancel the print in one go.
    A false alarm during the print raises the thresholds one step for the rest of it."""
    if body.feedback not in (None, "real", "false") or body.then not in (None, "resume", "pause", "cancel"):
        raise HTTPException(400, {"code": "detect_invalid"})
    conn = db.connect()
    try:
        r = conn.execute("SELECT * FROM detections WHERE id = ?", (hit,)).fetchone()
        if not r:
            raise HTTPException(404, {"code": "detect_hit_not_found"})
        if body.feedback:
            conn.execute("UPDATE detections SET feedback = ? WHERE id = ?", (body.feedback, hit))
            conn.commit()
        r = conn.execute("SELECT * FROM detections WHERE id = ?", (hit,)).fetchone()
    finally:
        conn.close()
    pid = r["printer_id"]
    w = watches.get(pid)
    if w and w.hit == hit and body.feedback:
        w.hit = None
        if body.feedback == "false":
            # same print: be more relaxed from now on and start scoring afresh
            w.relax += 1
            w.ewm = 0.0
            w.frames = 0
            w.warned = w.paused = False
    if body.feedback:
        await announce(pid)
    if body.then:
        a = manager.adapters.get(pid)
        if not a:
            raise HTTPException(404, {"code": "printer_not_found"})
        if body.then == "pause":
            push.manual_pause[pid] = time.time()
        try:
            await a.command(body.then)
        except PrinterError as e:
            raise HTTPException(409, {"code": e.code, "detail": e.detail, **e.extra}) from None
    return hit_public(r)


@router.get("/printers/{printer_id}/detect")
def get_detect(printer_id: int, user: dict = Depends(current_user)):
    if printer_id not in manager.rows:
        raise HTTPException(404, {"code": "printer_not_found"})
    return {**public(printer_id), "configured": bool(config()["url"])}


class DetectIn(BaseModel):
    on: bool
    action: str = "notify"
    sensitivity: str = "normal"


@router.put("/printers/{printer_id}/detect")
def put_detect(printer_id: int, body: DetectIn, user: dict = Depends(current_user)):
    if printer_id not in manager.rows:
        raise HTTPException(404, {"code": "printer_not_found"})
    if body.action not in ("notify", "pause") or body.sensitivity not in SENSITIVITY:
        raise HTTPException(400, {"code": "detect_invalid"})
    conn = db.connect()
    try:
        row = conn.execute("SELECT settings FROM printers WHERE id = ?", (printer_id,)).fetchone()
        settings = json.loads(row["settings"] or "{}")
        settings["detect"] = body.model_dump()
        conn.execute("UPDATE printers SET settings = ? WHERE id = ?", (json.dumps(settings), printer_id))
        conn.commit()
    finally:
        conn.close()
    manager.update_settings(printer_id, settings)
    return get_detect(printer_id, user)


@router.post("/detect/test")
async def test(user: dict = Depends(admin_user)):
    """Does Plateful reach the ML API? With a printer's camera frame also the whole chain (ML API fetches the frame)."""
    cfg = config()
    if not cfg["url"]:
        raise HTTPException(400, {"code": "detect_not_configured"})
    try:
        r = await net.client().get(f"{cfg['url']}/hc/", timeout=ML_TIMEOUT)
        r.raise_for_status()
    except httpx.HTTPError:
        raise HTTPException(502, {"code": "detect_unreachable"}) from None
    for pid in list(manager.adapters):
        jpg = await snapshot(pid)
        if jpg:
            try:
                dets = await ask_ml(cfg, jpg)
            except (httpx.HTTPError, ValueError):
                raise HTTPException(502, {"code": "detect_no_image", "detail": cfg["base"]}) from None
            total, _ = score(dets)
            return {"ok": True, "image": True, "printer_id": pid, "score": round(total, 3)}
    return {"ok": True, "image": False}
