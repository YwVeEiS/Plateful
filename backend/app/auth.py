"""Sign-in, sessions, setup and own account."""

import hashlib
import json
import re
import secrets
import sqlite3
import threading
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from . import config, current_version
from .db import get_app_settings, get_db, row, set_app_settings, shown_app_settings, transaction

router = APIRouter(prefix="/api/auth", tags=["auth"])
me_router = APIRouter(prefix="/api/me", tags=["me"])

_ph = PasswordHasher()
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{2,32}$")
MIN_PASSWORD = 8
ACCENTS = ("blue", "indigo", "purple", "pink", "red", "orange", "yellow", "green", "teal", "graphite")

DEFAULT_SETTINGS = {
    "language": "auto",  # auto | de | en
    "theme": "auto",  # auto | light | dark
    "accent": "",  # empty = the installation's accent colour
    "advanced": False,  # advanced switch in the print flow
    "precheck": True,  # notes of the pre-print check after slicing (real errors always show)
    "precheck_hidden": [],  # notes hidden with "Don't show again" (ids from the web app's lib/precheck.js)
    "expert": False,  # experienced mode: hides the help for beginners (explanations, tips, learning path)
    "first_layer": False,  # look at the first layer of own prints (camera frame after layer 1, firstlayer.py)
}
PRECHECK_HIDDEN_MAX = 200
PRECHECK_ID_MAX = 120


def now_utc() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(hash_: str, pw: str) -> bool:
    try:
        return _ph.verify(hash_, pw)
    except (VerifyMismatchError, InvalidHashError):
        return False


def validate_credentials(username: str, password: str) -> None:
    if not USERNAME_RE.match(username):
        raise HTTPException(400, {"code": "username_invalid"})
    if len(password) < MIN_PASSWORD:
        raise HTTPException(400, {"code": "password_short", "min": MIN_PASSWORD})


def clean_settings(values: dict, base: dict | None = None) -> dict:
    out = {**DEFAULT_SETTINGS, **(base or {})}
    for k, v in values.items():
        if k not in DEFAULT_SETTINGS or type(v) is not type(DEFAULT_SETTINGS[k]):
            continue
        if k == "language" and v not in ("auto", "de", "en"):
            continue
        if k == "theme" and v not in ("auto", "light", "dark"):
            continue
        if k == "accent" and v not in ("", *ACCENTS):
            continue
        if k == "precheck_hidden":
            v = clean_hidden(v)
        out[k] = v
    return out


def clean_hidden(v: list) -> list:
    """Hidden pre-check notes: short strings, no duplicates, the newest PRECHECK_HIDDEN_MAX."""
    out: list[str] = []
    for x in v:
        if isinstance(x, str) and 0 < len(x) <= PRECHECK_ID_MAX and x not in out:
            out.append(x)
    return out[-PRECHECK_HIDDEN_MAX:]


def public_user(u: dict) -> dict:
    settings = clean_settings(json.loads(u.get("settings") or "{}"))
    return {
        "id": u["id"],
        "username": u["username"],
        "display_name": u.get("display_name") or u["username"],
        "role": u["role"],
        "is_admin": u["role"] == "admin",
        "is_requester": u["role"] == "requester",
        "settings": settings,
    }


# --- Sitzungen ---------------------------------------------------------------


def create_session(
    conn: sqlite3.Connection, response: Response, request: Request, user_id: int, remember: bool
) -> None:
    token = secrets.token_urlsafe(32)
    days = config.SESSION_DAYS if remember else 1
    conn.execute(
        "INSERT INTO sessions(token_hash, user_id, expires_at, user_agent) VALUES (?,?,?,?)",
        (
            hash_token(token),
            user_id,
            iso(now_utc() + timedelta(days=days)),
            request.headers.get("user-agent", "")[:200],
        ),
    )
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (iso(now_utc()),))
    response.set_cookie(
        config.SESSION_COOKIE,
        token,
        max_age=days * 86400 if remember else None,
        httponly=True,
        samesite="lax",
        # Secure only over HTTPS, otherwise signing in over http://IP:8320 doesn't work
        secure=request.url.scheme == "https",
        path="/",
    )


TOKEN_PREFIX = "plf_"


def token_user(request, conn: sqlite3.Connection) -> dict | None:
    """Access token in the header "Authorization: Bearer plf_…" (other programs, MCP servers)."""
    h = request.headers.get("authorization") or ""
    if not h.lower().startswith("bearer "):
        return None
    token = h[7:].strip()
    if not token.startswith(TOKEN_PREFIX):
        return None
    r = row(
        conn.execute(
            """SELECT u.*, t.id AS token_id FROM api_tokens t JOIN users u ON u.id = t.user_id
           WHERE t.token_hash = ? AND u.disabled = 0""",
            (hash_token(token),),
        )
    )
    if r:
        conn.execute("UPDATE api_tokens SET last_used = ? WHERE id = ?", (iso(now_utc()), r.pop("token_id")))
    return r


def session_user(request, conn: sqlite3.Connection) -> dict | None:
    """Request or WebSocket: the user of the session in the cookie, otherwise of the access token."""
    # With a Bearer header only the token counts (these calls are exempt from the CSRF check)
    if (request.headers.get("authorization") or "").lower().startswith("bearer "):
        return token_user(request, conn)
    token = request.cookies.get(config.SESSION_COOKIE)
    if not token:
        return None
    return row(
        conn.execute(
            """SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id
           WHERE s.token_hash = ? AND s.expires_at > ? AND u.disabled = 0""",
            (hash_token(token), iso(now_utc())),
        )
    )


def request_user(request, conn: sqlite3.Connection) -> dict | None:
    """session_user, but only once per request: the middleware (main.Gate) may have looked it up already and keeps
    the result in request.state.user (None = looked up, nobody signed in)."""
    state = request.scope.setdefault("state", {})
    if "user" not in state:
        state["user"] = session_user(request, conn)
    return state["user"]


def current_user(request: Request, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    u = request_user(request, conn)
    if not u:
        raise HTTPException(401, {"code": "not_logged_in"})
    return u


def admin_user(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(403, {"code": "admin_only"})
    return user


# --- Protection against password guessing -----------------------------------------------
_fail_lock = threading.Lock()
_failures: dict[str, list[float]] = {}
FAIL_WINDOW = 600
FAIL_MAX = 10


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def check_rate(request: Request) -> None:
    ip = _client_ip(request)
    with _fail_lock:
        times = [t for t in _failures.get(ip, []) if t > time.time() - FAIL_WINDOW]
        _failures[ip] = times
        if len(times) >= FAIL_MAX:
            raise HTTPException(429, {"code": "too_many_attempts"})


def record_failure(request: Request) -> None:
    with _fail_lock:
        _failures.setdefault(_client_ip(request), []).append(time.time())


def reset_failures() -> None:
    with _fail_lock:
        _failures.clear()


# --- Admin on first start --------------------------------------------------


def bootstrap_admin(conn: sqlite3.Connection) -> None:
    if not (config.ADMIN_USER and config.ADMIN_PASSWORD):
        return
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        conn.execute(
            "INSERT INTO users(username, password_hash, role) VALUES (?,?, 'admin')",
            (config.ADMIN_USER, hash_password(config.ADMIN_PASSWORD)),
        )


# --- Routen -----------------------------------------------------------------


class LoginIn(BaseModel):
    username: str
    password: str
    remember: bool = True


class SetupIn(BaseModel):
    username: str
    password: str
    display_name: str = ""
    instance_name: str = "Plateful"
    language: str = "auto"
    accent: str = "blue"


class RegisterIn(BaseModel):
    username: str
    password: str
    display_name: str = ""
    code: str


class ResetIn(BaseModel):
    token: str
    password: str


# Start pages of the apps: Tauri (Mac/Linux, Windows) and Android (WebView with built-in pages)
LOCAL_APPS = ("tauri://localhost", "http://tauri.localhost", "https://appassets.androidplatform.net")


@router.get("/local")
def local_login(key: str, request: Request, app: str = "", to: str = "#/", conn: sqlite3.Connection = Depends(get_db)):
    """Local mode: the desktop app opens this address with its key and is signed in with that.
    The first time, Plateful creates an admin "lokal" for this (random password, sign-in only through the app)."""
    host = request.client.host if request.client else ""
    if not config.LOCAL_KEY or host not in ("127.0.0.1", "::1") or not secrets.compare_digest(key, config.LOCAL_KEY):
        raise HTTPException(404, {"code": "not_found"})
    u = row(conn.execute("SELECT * FROM users WHERE role = 'admin' ORDER BY id LIMIT 1"))
    with transaction(conn):
        if not u:
            cur = conn.execute(
                "INSERT INTO users(username, password_hash, role) VALUES (?,?, 'admin')",
                ("lokal", hash_password(secrets.token_urlsafe(24))),
            )
            u = {"id": cur.lastrowid}
        # to: target in the web app, e.g. "Open from link" from a slicer button
        hash_ = to if to.startswith("#/") and len(to) < 4000 and not any(c in to for c in "\r\n") else "#/"
        target = "/" + (f"?platefulApp={quote(app, safe='')}" if app in LOCAL_APPS else "") + hash_
        response = RedirectResponse(target, status_code=303)
        create_session(conn, response, request, u["id"], True)
    return response


@router.get("/state")
def state(request: Request, conn: sqlite3.Connection = Depends(get_db)):
    setup_needed = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    u = session_user(request, conn)
    return {
        "setup_needed": setup_needed,
        "user": public_user(u) if u else None,
        "app": shown_app_settings(get_app_settings(conn)),
        "version": current_version(),
        "local": bool(config.LOCAL_KEY),  # the app's local mode (built-in backend)
    }


@router.post("/setup")
def setup(body: SetupIn, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_db)):
    """Setup wizard: first account (admin) and basic settings. Only works while there is no account."""
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
        raise HTTPException(409, {"code": "already_set_up"})
    username = body.username.strip()
    validate_credentials(username, body.password)
    with transaction(conn):
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
            raise HTTPException(409, {"code": "already_set_up"})
        lang = body.language if body.language in ("auto", "de", "en") else "auto"
        accent = body.accent if body.accent in ACCENTS else "blue"
        name = body.instance_name.strip()[:40] or "Plateful"
        set_app_settings(conn, {"instance_name": name, "default_language": lang, "accent": accent})
        cur = conn.execute(
            "INSERT INTO users(username, display_name, password_hash, role, settings) VALUES (?,?,?, 'admin', ?)",
            (
                username,
                body.display_name.strip()[:40],
                hash_password(body.password),
                json.dumps(clean_settings({"language": lang})),
            ),
        )
        create_session(conn, response, request, cur.lastrowid, True)
    return {"user": public_user(row(conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,))))}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_db)):
    check_rate(request)
    u = row(conn.execute("SELECT * FROM users WHERE username = ?", (body.username.strip(),)))
    if not u or not verify_password(u["password_hash"], body.password):
        record_failure(request)
        raise HTTPException(401, {"code": "login_failed"})
    if u["disabled"]:
        raise HTTPException(403, {"code": "account_disabled"})
    if _ph.check_needs_rehash(u["password_hash"]):
        conn.execute("UPDATE users SET password_hash=? WHERE id=?", (hash_password(body.password), u["id"]))
    create_session(conn, response, request, u["id"], body.remember)
    return {"user": public_user(u)}


@router.post("/logout")
def logout(request: Request, response: Response, conn: sqlite3.Connection = Depends(get_db)):
    token = request.cookies.get(config.SESSION_COOKIE)
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))
    response.delete_cookie(config.SESSION_COOKIE, path="/")
    return {"ok": True}


def valid_invite(conn: sqlite3.Connection, code: str) -> dict | None:
    return row(
        conn.execute(
            "SELECT * FROM invites WHERE code = ? AND expires_at > ? AND used_count < max_uses",
            (code.strip(), iso(now_utc())),
        )
    )


@router.get("/invite/{code}")
def check_invite(code: str, conn: sqlite3.Connection = Depends(get_db)):
    inv = valid_invite(conn, code)
    return {"valid": inv is not None, "instance_name": get_app_settings(conn)["instance_name"]}


@router.post("/register")
def register(body: RegisterIn, request: Request, response: Response, conn: sqlite3.Connection = Depends(get_db)):
    check_rate(request)
    username = body.username.strip()
    validate_credentials(username, body.password)
    with transaction(conn):
        inv = valid_invite(conn, body.code)
        if not inv:
            record_failure(request)
            raise HTTPException(403, {"code": "invite_invalid"})
        if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            raise HTTPException(409, {"code": "username_taken"})
        conn.execute("UPDATE invites SET used_count = used_count + 1 WHERE code = ?", (inv["code"],))
        lang = get_app_settings(conn)["default_language"]
        cur = conn.execute(
            "INSERT INTO users(username, display_name, password_hash, role, settings) VALUES (?,?,?,?,?)",
            (
                username,
                body.display_name.strip()[:40],
                hash_password(body.password),
                inv["role"],
                json.dumps(clean_settings({"language": lang})),
            ),
        )
        create_session(conn, response, request, cur.lastrowid, True)
    return {"user": public_user(row(conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,))))}


@router.post("/reset")
def reset_password(body: ResetIn, request: Request, conn: sqlite3.Connection = Depends(get_db)):
    check_rate(request)
    if len(body.password) < MIN_PASSWORD:
        raise HTTPException(400, {"code": "password_short", "min": MIN_PASSWORD})
    with transaction(conn):
        r = row(
            conn.execute(
                "SELECT * FROM password_resets WHERE token_hash = ? AND expires_at > ?",
                (hash_token(body.token), iso(now_utc())),
            )
        )
        if not r:
            record_failure(request)
            raise HTTPException(400, {"code": "reset_invalid"})
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(body.password), r["user_id"]))
        conn.execute("DELETE FROM password_resets WHERE user_id = ?", (r["user_id"],))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (r["user_id"],))
    return {"ok": True}


# --- Own account ------------------------------------------------------------


class PasswordIn(BaseModel):
    old_password: str
    new_password: str


class ProfileIn(BaseModel):
    display_name: str


class SettingsIn(BaseModel):
    settings: dict = Field(default_factory=dict)


@me_router.get("")
def me(user: dict = Depends(current_user)):
    return {"user": public_user(user)}


@me_router.put("/profile")
def save_profile(body: ProfileIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    conn.execute("UPDATE users SET display_name = ? WHERE id = ?", (body.display_name.strip()[:40], user["id"]))
    return {"user": public_user(row(conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],))))}


@me_router.post("/password")
def change_password(
    body: PasswordIn,
    request: Request,
    response: Response,
    user: dict = Depends(current_user),
    conn: sqlite3.Connection = Depends(get_db),
):
    if not verify_password(user["password_hash"], body.old_password):
        raise HTTPException(400, {"code": "old_password_wrong"})
    if len(body.new_password) < MIN_PASSWORD:
        raise HTTPException(400, {"code": "password_short", "min": MIN_PASSWORD})
    with transaction(conn):
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(body.new_password), user["id"]))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
        create_session(conn, response, request, user["id"], True)
    return {"ok": True}


@me_router.put("/settings")
def save_settings(body: SettingsIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    current = clean_settings(body.settings, json.loads(user["settings"] or "{}"))
    conn.execute("UPDATE users SET settings = ? WHERE id = ?", (json.dumps(current), user["id"]))
    return {"settings": current}
