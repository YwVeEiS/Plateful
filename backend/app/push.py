"""Push notifications (Web Push with VAPID): print finished, problem, pause.

The keys are created on first start in DATA_DIR/vapid.pem. Each device subscribes with its
subscription (service worker of the web app). On the iPhone this only works from the web app on the home screen.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import sqlite3
import time
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import config, db
from .auth import current_user
from .db import get_db, rows, transaction
from .printers.manager import manager

log = logging.getLogger("plateful.push")
router = APIRouter(prefix="/api/push", tags=["push"])
# URL of a sample frame of the failure detection for the test notification; set by detect.py (which imports push)
sample_image: Callable[[], str] | None = None

KEY_FILE = config.DATA_DIR / "vapid.pem"
SUBJECT = os.environ.get("PLATEFUL_PUSH_SUBJECT", "mailto:plateful@example.com")
KINDS = ("finished", "problem", "paused", "queue", "refill", "wish", "maintenance", "first_layer", "swap")
_public_key: str | None = None
manual_pause: dict[int, float] = {}  # printer → time when someone paused in Plateful
# set by swapwatch.py: a pause planned for a spool swap, it has its own notification
pause_expected: Callable[[int, dict], bool] | None = None


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def public_key() -> str | None:
    """Public VAPID key (creates the key pair on the first call)."""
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
def subscribe(
    body: SubIn, request: Request, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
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
            (
                user["id"],
                body.endpoint,
                p256dh,
                auth,
                request.headers.get("user-agent", "")[:200],
                json.dumps(_clean_prefs(body.prefs)),
            ),
        )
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
    r = conn.execute(
        "SELECT prefs FROM push_subs WHERE endpoint = ? AND user_id = ?", (body.endpoint, user["id"])
    ).fetchone()
    return {"subscribed": bool(r), "prefs": json.loads(r["prefs"]) if r else _clean_prefs({})}


class TestIn(BaseModel):
    image: bool = False  # like a hit of the failure detection: sample picture and buttons (admins only)


@router.post("/test")
async def test(body: TestIn | None = None, user: dict = Depends(current_user)):
    if body and body.image:
        if user["role"] != "admin":
            raise HTTPException(403, {"code": "admin_only"})
        post = "/api/push/test/action"
        n = await notify(
            "test",
            "Plateful: pausiert – sieht nach Spaghetti aus",
            "Test: So sieht eine Meldung der Fehlererkennung aus. Die Knöpfe ändern nichts.",
            url="#/",
            tag="test-detect",
            user_id=user["id"],
            image=sample_image() if sample_image else None,
            actions=[
                {"action": "resume", "title": "Weiterdrucken (Fehlalarm)", "post": post, "body": {"then": "resume"}},
                {"action": "cancel", "title": "Abbrechen", "post": post, "body": {"then": "cancel"}},
            ],
        )
        return {"sent": n}  # the Android app shows it from the notices, so 0 Web Push subscriptions is fine
    n = await notify("test", "Plateful", "Mitteilungen sind eingeschaltet.", url="#/", user_id=user["id"])
    if not n:
        raise HTTPException(409, {"code": "push_none"})
    return {"sent": n}


class TestActionIn(BaseModel):
    then: str = Field(default="", max_length=20)


@router.post("/test/action")
async def test_action(body: TestActionIn, user: dict = Depends(current_user)):
    """Button of the test notification: changes nothing, answers with a notification that it arrived."""
    await notify(
        "test",
        "Plateful",
        f"Knopf „{body.then}“ ist angekommen.",
        url="#/",
        tag="test-detect",
        user_id=user["id"],
        keep=True,
    )
    return {"ok": True}


# --- Sending ---------------------------------------------------------------------------


def _send_one(sub: dict, payload: str) -> int:
    import requests  # comes with pywebpush
    from pywebpush import WebPushException, webpush  # optional: not on the device (requirements-device.txt)

    try:
        webpush(
            {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}},
            data=payload,
            vapid_private_key=str(KEY_FILE),
            vapid_claims={"sub": SUBJECT},
            ttl=6 * 3600,
            timeout=10,
        )
        return 200
    except WebPushException as e:
        code = e.response.status_code if e.response is not None else 0
        log.info("Push an %s…: %s", sub["endpoint"][:40], code or e)
        return code
    except (requests.RequestException, ValueError, TypeError) as e:  # push service unreachable, broken subscription
        log.info("Push: %s", e)
        return 0
    except Exception:  # noqa: BLE001 – one recipient must not stop the others
        log.exception("Push")
        return 0


async def notify(
    kind: str,
    title: str,
    body: str,
    url: str = "#/",
    tag: str | None = None,
    user_id: int | None = None,
    image: str | None = None,
    actions: list[dict] | None = None,
    keep: bool = False,
) -> int:
    """Send to all subscriptions (or one account's) that want this kind of notification. Returns the count.
    Also kept as a notice for apps without Web Push (Android, /api/push/notices); test notifications only with a
    picture or `keep`.
    image: URL path of a picture that loads without sign-in (signed), actions: buttons
    [{action, title, post, body}], each one a POST to `post` with `body` (with the session cookie)."""
    if kind != "test" or image or keep:
        _keep_notice(kind, title, body, url, tag or kind, user_id, image, actions)
    if not public_key():
        return 0
    conn = db.connect()
    try:
        q = "SELECT s.* FROM push_subs s JOIN users u ON u.id = s.user_id"
        args: list = []
        if user_id:
            q += " WHERE s.user_id = ?"
            args.append(user_id)
        else:
            # notifications for everyone (printer events) never go to wish accounts
            q += " WHERE u.role != 'requester'"
        subs = [
            s for s in rows(conn.execute(q, args)) if kind == "test" or json.loads(s["prefs"] or "{}").get(kind, True)
        ]
    finally:
        conn.close()
    if not subs:
        return 0
    data = {"title": title, "body": body, "url": url, "tag": tag or kind}
    if image:
        data["image"] = image
    if actions:
        data["actions"] = actions
    payload = json.dumps(data)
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


def printer_name(printer_id: int) -> str:
    return (manager.rows.get(printer_id) or {}).get("name") or "Drucker"


async def notify_printer(
    kind: str, printer_id: int, title: str, body: str, tag: str | None = None, url: str | None = None, **extra
) -> int:
    """A notification about one printer for everyone who gets printer events: title "<printer>: <title>",
    opens the printer's page. Own tag per kind (printer-<id>-<kind>), so it doesn't replace the print's
    notification. For features that report something about a printer (maintenance, first layer)."""
    return await notify(
        kind,
        f"{printer_name(printer_id)}: {title}",
        body,
        url or f"#/printer/{printer_id}",
        tag or f"printer-{printer_id}-{kind}",
        **extra,
    )


# --- Notices for apps without Web Push ---------------------------------------------------

NOTICE_DAYS = 3


def _keep_notice(
    kind: str,
    title: str,
    body: str,
    url: str,
    tag: str,
    user_id: int | None,
    image: str | None = None,
    actions: list[dict] | None = None,
) -> None:
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO notices(user_id, kind, title, body, url, tag, image, actions) VALUES (?,?,?,?,?,?,?,?)",
            (user_id, kind, title, body, url, tag, image, json.dumps(actions) if actions else None),
        )
        conn.execute("DELETE FROM notices WHERE created_at < datetime('now', ?)", (f"-{NOTICE_DAYS} days",))
    except sqlite3.Error:
        log.exception("Keeping notice")
    finally:
        conn.close()


@router.get("/notices")
def notices(after: int = -1, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Notifications after the id `after` (the Android app asks every few seconds while a printer is busy).
    after=-1: none, only the latest id to start from."""
    last = conn.execute("SELECT COALESCE(MAX(id), 0) FROM notices").fetchone()[0]
    if after < 0:
        return {"notices": [], "last": last}
    # notices for everyone (user_id NULL: printer events) not for wish accounts
    everyone = "user_id IS NULL OR " if user["role"] != "requester" else ""
    items = rows(
        conn.execute(
            "SELECT id, kind, title, body, url, tag, image, actions, created_at FROM notices "
            f"WHERE id > ? AND ({everyone}user_id = ?) ORDER BY id LIMIT 50",
            (after, user["id"]),
        )
    )
    for n in items:
        n["actions"] = json.loads(n["actions"]) if n["actions"] else []
        if not n["image"]:
            del n["image"]
    return {"notices": items, "last": max([last, *[n["id"] for n in items]])}


# --- Events from the printer -----------------------------------------------------------


def _pretty(name: str | None) -> str:
    if not name:
        return ""
    n = name.rsplit("/", 1)[-1]
    for ext in (".gcode.3mf", ".gcode", ".3mf"):
        n = n.removesuffix(ext)
    parts = n.rsplit("_", 1)
    if len(parts) == 2 and parts[1].isdigit():
        n = parts[0]
    return short_name(n.replace("_", " "))


def short_name(name: str, limit: int = 48) -> str:
    """A long name cut in the middle (start and end, where the version is, stay), so that the rest of
    the notification ("… ist fertig") is still visible: systems show only a few lines of it."""
    if len(name) <= limit:
        return name
    tail = (limit - 1) // 3
    return f"{name[: limit - 1 - tail].rstrip()}…{name[-tail:].lstrip()}"


# Bambu error codes with a text (as in the web app's printers.bambu), others are named by their code
BAMBU_TEXTS = {
    "0500803C": "Die Düse am Drucker passt nicht zur Druckdatei",
    "05008036": "Die Druckdatei ist für ein anderes Druckermodell",
    "03008009": "Das Druckbett heizt nicht richtig",
}


def report(cur: dict) -> str:
    """What the printer reports, readable: Bambu codes (print_error, HMS) or Klipper's text."""
    err = str(cur.get("error") or "")
    if err.startswith("bambu_"):
        code = err[6:]
        return BAMBU_TEXTS.get(code) or f"Meldung am Drucker ({code[:4]}-{code[4:]})"
    if err == "print_failed":
        return "Der Druck ist fehlgeschlagen"
    if err:
        return err
    msg = str(cur.get("message") or "")
    m = re.match(r"^([0-9A-F]{8})_([0-9A-F]{8})", msg)
    if m:
        return f"Meldung am Drucker ({m[1][:4]}-{m[1][4:]}-{m[2][:4]}-{m[2][4:]})"
    return msg


def refill_text(r: dict) -> str:
    src, to = r.get("from"), r.get("to")
    empty = f"Die Spule in Slot {src} ist leer." if src else "Eine Spule ist leer."
    if to and to != src:
        nxt = f"Der Drucker nimmt jetzt das gleiche Filament aus Slot {to}"
    elif to:
        nxt = f"Der Drucker lädt das neue Filament in Slot {to}"
    else:
        nxt = "Der Drucker nimmt jetzt das gleiche Filament aus einem anderen Slot"
    return f"{empty} {nxt} und druckt von selbst weiter. Du musst nichts tun."


async def on_printer_change(printer_id: int, prev: dict, cur: dict) -> None:
    was, now = prev.get("status"), cur.get("status")
    refill = cur.get("stage") == "refilling" and prev.get("stage") != "refilling" and was and was != "offline"
    if not refill and (not was or was == now):
        return
    row = manager.rows.get(printer_id) or {}
    printer = row.get("name") or "Drucker"
    job = _pretty(cur.get("job_name") or cur.get("job_file") or prev.get("job_name"))
    url = f"#/printer/{printer_id}"
    tag = f"printer-{printer_id}"
    if refill:
        # the printer feeds the same filament from another slot by itself: an info, nothing to do
        await notify("refill", f"{printer}: Filament wird nachgeladen", refill_text(cur.get("refill") or {}), url, tag)
        return
    if was in ("printing", "preparing", "paused") and now == "finished":
        await notify(
            "finished",
            f"{printer}: fertig",
            f"„{job}“ ist fertig. Platte abnehmen nicht vergessen." if job else "Der Druck ist fertig.",
            url,
            tag,
        )
    elif now == "error" and was != "offline":
        await notify("problem", f"{printer}: Problem", report(cur) or "Der Drucker meldet einen Fehler.", url, tag)
    elif (
        now == "paused"
        and was in ("printing", "preparing")
        and cur.get("stage") != "paused_user"
        and time.time() - manual_pause.get(printer_id, 0) > 120
        and not (pause_expected and pause_expected(printer_id, cur))
    ):
        reason = report(cur) or cur.get("stage") or ""
        await notify(
            "paused", f"{printer}: pausiert", f"„{job}“ wurde angehalten{f' ({reason})' if reason else ''}.", url, tag
        )
