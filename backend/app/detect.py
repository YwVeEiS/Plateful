"""Fehlererkennung („Spaghetti-Erkennung“) mit der Obico-ML-API (selbst gehostet, z. B. Container
`thespaghettidetective/ml_api`).

Die ML-API holt das Bild selbst per URL: `GET <url>/p/?img=<Bild-URL>` (optional `Authorization: Bearer <Token>`),
Antwort `{"detections": [[Name, Konfidenz, [x, y, b, h]], …]}`, Gesundheit unter `GET <url>/hc/`.
Plateful stellt jedes Kamerabild deshalb kurz unter einer einmaligen Adresse bereit (`/api/detect/frame/<Marke>.jpg`).

Bewertung wie bei Obico vereinfacht: Summe der Konfidenzen je Bild, geglättet (EWMA). Über der Warnschwelle kommt
eine Mitteilung (einmal je Druck), über der Pausenschwelle wird pausiert, wenn das am Drucker eingestellt ist.
Die ersten Minuten eines Drucks zählen nicht (erste Schicht, Kamera stellt sich ein).
"""
import asyncio
import json
import logging
import secrets
import socket
import time
from dataclasses import dataclass, field
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from . import db, push
from .auth import admin_user, current_user
from .cameras import CameraError, relay
from .printers.base import PrinterError
from .printers.manager import manager

log = logging.getLogger("plateful.detect")
router = APIRouter(prefix="/api")

INTERVAL = 20          # Sekunden zwischen zwei Bildern je Drucker
WARMUP = 180           # Sekunden nach Druckbeginn ohne Bewertung
ALPHA = 0.3            # Glättung
FRAME_TTL = 60         # so lange ist ein bereitgestelltes Bild abrufbar
SENSITIVITY = {        # (warnen, pausieren) für die geglättete Summe der Konfidenzen
    "low": (0.6, 0.95),
    "normal": (0.4, 0.7),
    "high": (0.25, 0.5),
}
PORT = 8321

_frames: dict[str, tuple[float, bytes]] = {}


@dataclass
class Watch:
    """Zustand je Drucker während eines Drucks."""
    job: str | None = None
    since: float = 0.0
    ewm: float = 0.0
    last: float = 0.0          # letzte Summe
    at: float = 0.0            # Zeitpunkt der letzten Bewertung
    frames: int = 0
    warned: bool = False
    paused: bool = False
    error: str | None = None
    boxes: list = field(default_factory=list)


watches: dict[int, Watch] = {}


def lan_ip() -> str:
    """Eigene Adresse im LAN (für die Bild-URL, die die ML-API abruft). Es wird nichts gesendet."""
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
    return {"url": (s.get("detect_url") or "").rstrip("/"), "token": s.get("detect_token") or "",
            "base": (s.get("detect_base") or "").rstrip("/") or f"http://{lan_ip()}:{PORT}"}


def printer_cfg(printer_id: int) -> dict:
    d = ((manager.rows.get(printer_id) or {}).get("settings") or {}).get("detect") or {}
    return {"on": bool(d.get("on")), "action": d.get("action") if d.get("action") in ("notify", "pause") else "notify",
            "sensitivity": d.get("sensitivity") if d.get("sensitivity") in SENSITIVITY else "normal"}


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


async def ask_ml(cfg: dict, jpg: bytes, client: httpx.AsyncClient | None = None) -> list:
    tok = offer_frame(jpg)
    img = f"{cfg['base']}/api/detect/frame/{tok}.jpg"
    headers = {"Authorization": f"Bearer {cfg['token']}"} if cfg["token"] else {}
    own = client is None
    client = client or httpx.AsyncClient(timeout=30)
    try:
        r = await client.get(f"{cfg['url']}/p/?img={quote(img, safe='')}", headers=headers)
        r.raise_for_status()
        return r.json().get("detections") or []
    finally:
        _frames.pop(tok, None)
        if own:
            await client.aclose()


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


async def check(printer_id: int, cfg: dict, ask=ask_ml, now: float | None = None) -> Watch | None:
    """Ein Durchgang für einen Drucker. Gibt den Zustand zurück (None = nicht überwacht)."""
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
        log.info("ML-API für Drucker %s: %s", printer_id, e)
        return w
    w.error = None
    w.last, w.boxes = score(dets)
    w.ewm = w.last if not w.frames else ALPHA * w.last + (1 - ALPHA) * w.ewm
    w.frames += 1
    warn, pause = SENSITIVITY[pc["sensitivity"]]
    if w.frames < 3:
        return w
    name = (manager.rows.get(printer_id) or {}).get("name") or "Drucker"
    url = f"#/printer/{printer_id}"
    if pc["action"] == "pause" and w.ewm >= pause and not w.paused:
        w.paused = True
        push.manual_pause[printer_id] = now  # keine zweite Mitteilung „pausiert“
        try:
            await a.command("pause")
            await push.notify("problem", f"{name}: pausiert", "Die Fehlererkennung hat etwas Verdächtiges gesehen "
                              "und den Druck angehalten. Bitte nachsehen.", url, f"detect-{printer_id}")
        except PrinterError as e:
            await push.notify("problem", f"{name}: Druck sieht schief aus", f"Pausieren ging nicht ({e}). Bitte nachsehen.",
                              url, f"detect-{printer_id}")
        w.warned = True
    elif w.ewm >= warn and not w.warned:
        w.warned = True
        await push.notify("problem", f"{name}: Druck sieht schief aus",
                          "Die Fehlererkennung sieht etwas, das nach Spaghetti aussieht. Bitte nachsehen.",
                          url, f"detect-{printer_id}")
    return w


def public(printer_id: int) -> dict:
    pc = printer_cfg(printer_id)
    w = watches.get(printer_id)
    out = {**pc, "active": bool(w)}
    if w:
        warn, pause = SENSITIVITY[pc["sensitivity"]]
        level = "ok" if w.ewm < warn else ("warn" if w.ewm < pause else "bad")
        out.update({"level": level if w.frames >= 3 else "learning", "score": round(w.ewm, 3), "frames": w.frames,
                    "checked": w.at or None, "error": w.error, "paused": w.paused})
    return out


async def loop() -> None:
    while True:
        await asyncio.sleep(5)
        try:
            cfg = config()
            if not cfg["url"]:
                continue
            for pid in list(manager.adapters):
                try:
                    await check(pid, cfg)
                except Exception:  # noqa: BLE001 – die Schleife darf nicht sterben
                    log.exception("Fehlererkennung Drucker %s", pid)
        except Exception:  # noqa: BLE001
            log.exception("Fehlererkennung")


# --- API ------------------------------------------------------------------------------

@router.get("/detect/frame/{tok}.jpg")
def frame(tok: str):
    # ohne Anmeldung: die ML-API ruft das Bild ab; die Marke ist zufällig und nur kurz gültig
    item = _frames.get(tok)
    if not item or time.time() - item[0] > FRAME_TTL:
        raise HTTPException(404)
    return Response(item[1], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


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
    """Erreicht Plateful die ML-API? Mit Kamerabild eines Druckers auch die ganze Kette (ML-API holt das Bild)."""
    cfg = config()
    if not cfg["url"]:
        raise HTTPException(400, {"code": "detect_not_configured"})
    async with httpx.AsyncClient(timeout=30) as c:
        try:
            r = await c.get(f"{cfg['url']}/hc/")
            r.raise_for_status()
        except httpx.HTTPError:
            raise HTTPException(502, {"code": "detect_unreachable"}) from None
        for pid in list(manager.adapters):
            jpg = await snapshot(pid)
            if jpg:
                try:
                    dets = await ask_ml(cfg, jpg, c)
                except (httpx.HTTPError, ValueError):
                    raise HTTPException(502, {"code": "detect_no_image", "detail": cfg["base"]}) from None
                total, _ = score(dets)
                return {"ok": True, "image": True, "printer_id": pid, "score": round(total, 3)}
    return {"ok": True, "image": False}
