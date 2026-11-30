"""Push-Mitteilungen (Web Push mit VAPID): Druck fertig, Problem, Pause.

Die Schlüssel entstehen beim ersten Start in DATA_DIR/vapid.pem. Jedes Gerät meldet sich mit seinem
Abo an (Service Worker der WebApp). Auf dem iPhone geht das nur aus der Web-App auf dem Home-Bildschirm.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import sqlite3
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import config, db
from .auth import current_user
from .db import get_db, rows, transaction

log = logging.getLogger("plateful.push")
router = APIRouter(prefix="/api/push", tags=["push"])

KEY_FILE = config.DATA_DIR / "vapid.pem"
SUBJECT = os.environ.get("PLATEFUL_PUSH_SUBJECT", "mailto:plateful@example.com")
KINDS = ("finished", "problem", "paused", "queue")
_public_key: str | None = None
manual_pause: dict[int, float] = {}   # Drucker → Zeitpunkt, als jemand in Plateful pausiert hat


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def public_key() -> str | None:
    """Öffentlicher VAPID-Schlüssel (legt das Schlüsselpaar beim ersten Aufruf an)."""
    global _public_key
    if _public_key:
        return _public_key
    try:
        from cryptography.hazmat.primitives import serialization
        from py_vapid import Vapid
    except ImportError:
        return None
    if KEY_FILE.exists():
        v = Vapid.from_file(str(KEY_FILE))
    else:
        v = Vapid()
        v.generate_keys()
        KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        v.save_key(str(KEY_FILE))
        os.chmod(KEY_FILE, 0o600)
    raw = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    _public_key = _b64(raw)
    return _public_key


@router.get("/key")
def get_key(user: dict = Depends(current_user)):
    k = public_key()
    if not k:
        raise HTTPException(503, {"code": "push_unavailable"})
    return {"key": k}


class SubIn(BaseModel):
    endpoint: str = Field(min_length=10, max_length=1000)
    keys: dict
    prefs: dict = Field(default_factory=dict)


def _clean_prefs(p: dict) -> dict:
    return {k: bool(p.get(k, True)) for k in KINDS}


@router.post("/subscribe")
def subscribe(body: SubIn, request: Request, user: dict = Depends(current_user),
              conn: sqlite3.Connection = Depends(get_db)):
    if not body.endpoint.startswith("https://"):
        raise HTTPException(400, {"code": "invalid_input"})
    p256dh, auth = body.keys.get("p256dh"), body.keys.get("auth")
    if not p256dh or not auth:
        raise HTTPException(400, {"code": "invalid_input"})
    with transaction(conn):
        conn.execute(
            "INSERT INTO push_subs(user_id, endpoint, p256dh, auth, user_agent, prefs) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(endpoint) DO UPDATE SET user_id = excluded.user_id, p256dh = excluded.p256dh, "
            "auth = excluded.auth, prefs = excluded.prefs",
            (user["id"], body.endpoint, p256dh, auth, request.headers.get("user-agent", "")[:200],
             json.dumps(_clean_prefs(body.prefs))))
    return {"ok": True}


class EndpointIn(BaseModel):
    endpoint: str


@router.post("/unsubscribe")
def unsubscribe(body: EndpointIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    with transaction(conn):
        conn.execute("DELETE FROM push_subs WHERE endpoint = ? AND user_id = ?", (body.endpoint, user["id"]))
    return {"ok": True}


@router.post("/status")
def status(body: EndpointIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    r = conn.execute("SELECT prefs FROM push_subs WHERE endpoint = ? AND user_id = ?",
                     (body.endpoint, user["id"])).fetchone()
    return {"subscribed": bool(r), "prefs": json.loads(r["prefs"]) if r else _clean_prefs({})}


@router.post("/test")
async def test(user: dict = Depends(current_user)):
    n = await notify("test", "Plateful", "Mitteilungen sind eingeschaltet.", url="#/", user_id=user["id"])
    if not n:
        raise HTTPException(409, {"code": "push_none"})
    return {"sent": n}


# --- Senden ---------------------------------------------------------------------------

def _send_one(sub: dict, payload: str) -> int:
    from pywebpush import WebPushException, webpush
    try:
        webpush({"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}},
                data=payload, vapid_private_key=str(KEY_FILE), vapid_claims={"sub": SUBJECT},
                ttl=6 * 3600, timeout=10)
        return 200
    except WebPushException as e:
        code = e.response.status_code if e.response is not None else 0
        log.info("Push an %s…: %s", sub["endpoint"][:40], code or e)
        return code
    except Exception as e:  # noqa: BLE001
        log.info("Push: %s", e)
        return 0


async def notify(kind: str, title: str, body: str, url: str = "#/", tag: str | None = None,
                 user_id: int | None = None) -> int:
    """An alle Abos (bzw. eines Kontos) schicken, die diese Art Mitteilung wollen. Gibt die Anzahl zurück."""
    if not public_key():
        return 0
    conn = db.connect()
    try:
        q = "SELECT * FROM push_subs"
        args: list = []
        if user_id:
            q += " WHERE user_id = ?"
            args.append(user_id)
        subs = [s for s in rows(conn.execute(q, args))
                if kind == "test" or json.loads(s["prefs"] or "{}").get(kind, True)]
    finally:
        conn.close()
    if not subs:
        return 0
    payload = json.dumps({"title": title, "body": body, "url": url, "tag": tag or kind})
    results = await asyncio.gather(*(asyncio.to_thread(_send_one, s, payload) for s in subs))
    gone = [s["id"] for s, code in zip(subs, results) if code in (404, 410)]
    ok = [s["id"] for s, code in zip(subs, results) if 200 <= code < 300]
    if gone or ok:
        conn = db.connect()
        try:
            for sid in gone:
                conn.execute("DELETE FROM push_subs WHERE id = ?", (sid,))
            for sid in ok:
                conn.execute("UPDATE push_subs SET last_ok = CURRENT_TIMESTAMP WHERE id = ?", (sid,))
        finally:
            conn.close()
    return len(ok)


# --- Ereignisse vom Drucker -----------------------------------------------------------

def _pretty(name: str | None) -> str:
    if not name:
        return ""
    n = name.rsplit("/", 1)[-1]
    for ext in (".gcode.3mf", ".gcode", ".3mf"):
        n = n.removesuffix(ext)
    parts = n.rsplit("_", 1)
    if len(parts) == 2 and parts[1].isdigit():
        n = parts[0]
    return n.replace("_", " ")


async def on_printer_change(printer_id: int, prev: dict, cur: dict) -> None:
    from .printers.manager import manager
    was, now = prev.get("status"), cur.get("status")
    if not was or was == now:
        return
    row = manager.rows.get(printer_id) or {}
    printer = row.get("name") or "Drucker"
    job = _pretty(cur.get("job_name") or cur.get("job_file") or prev.get("job_name"))
    url = f"#/printer/{printer_id}"
    tag = f"printer-{printer_id}"
    if was in ("printing", "preparing", "paused") and now == "finished":
        await notify("finished", f"{printer}: fertig", f"„{job}“ ist fertig. Platte abnehmen nicht vergessen."
                     if job else "Der Druck ist fertig.", url, tag)
    elif now == "error" and was != "offline":
        await notify("problem", f"{printer}: Problem", str(cur.get("error") or "Der Drucker meldet einen Fehler."),
                     url, tag)
    elif (now == "paused" and was in ("printing", "preparing") and cur.get("stage") != "paused_user"
          and time.time() - manual_pause.get(printer_id, 0) > 120):
        reason = cur.get("message") or cur.get("stage") or ""
        await notify("paused", f"{printer}: pausiert", f"„{job}“ wurde angehalten{f' ({reason})' if reason else ''}.",
                     url, tag)
