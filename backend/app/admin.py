"""Admin: invitations, users and settings of the installation."""

import re
import secrets
import sqlite3
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .auth import admin_user, hash_token, iso, now_utc
from .db import get_app_settings, get_db, row, rows, set_app_settings, shown_app_settings, transaction
from .live import hub
from .settings_schema import ACCENTS

router = APIRouter(prefix="/api/admin", tags=["admin"])

# without easily confused characters (0/O, 1/l/I)
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _new_code() -> str:
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(12))
    return f"{raw[:4]}-{raw[4:8]}-{raw[8:]}"


class InviteIn(BaseModel):
    note: str = Field(default="", max_length=200)
    role: Literal["admin", "user", "requester"] = "user"
    days: int = Field(default=7, ge=1, le=365)
    max_uses: int = Field(default=1, ge=1, le=100)


@router.get("/invites")
def list_invites(user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    items = rows(
        conn.execute(
            """SELECT i.code, i.note, i.role, i.max_uses, i.used_count, i.expires_at, i.created_at,
                  u.username AS created_by
           FROM invites i LEFT JOIN users u ON u.id = i.created_by ORDER BY i.created_at DESC"""
        )
    )
    now = iso(now_utc())
    for i in items:
        i["valid"] = i["expires_at"] > now and i["used_count"] < i["max_uses"]
    return items


@router.post("/invites", status_code=201)
def create_invite(body: InviteIn, user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    code = _new_code()
    conn.execute(
        "INSERT INTO invites(code, created_by, note, role, max_uses, expires_at) VALUES (?,?,?,?,?,?)",
        (code, user["id"], body.note.strip(), body.role, body.max_uses, iso(now_utc() + timedelta(days=body.days))),
    )
    return {"code": code}


@router.delete("/invites/{code}")
def delete_invite(code: str, user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    conn.execute("DELETE FROM invites WHERE code = ?", (code,))
    return {"ok": True}


@router.get("/users")
def list_users(user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    items = rows(
        conn.execute(
            """SELECT u.id, u.username, u.display_name, u.role, u.disabled, u.created_at,
                  (SELECT MAX(created_at) FROM sessions WHERE user_id = u.id) AS last_login
           FROM users u ORDER BY u.username COLLATE NOCASE"""
        )
    )
    for u in items:
        u["disabled"] = bool(u["disabled"])
    return items


class UserPatch(BaseModel):
    role: Literal["admin", "user", "requester"] | None = None
    disabled: bool | None = None


def _other_user(conn: sqlite3.Connection, uid: int, me: dict) -> dict:
    if uid == me["id"]:
        raise HTTPException(400, {"code": "not_own_account"})
    u = row(conn.execute("SELECT * FROM users WHERE id = ?", (uid,)))
    if not u:
        raise HTTPException(404, {"code": "user_not_found"})
    return u


@router.put("/users/{uid}")
def update_user(
    uid: int, body: UserPatch, user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)
):
    with transaction(conn):
        _other_user(conn, uid, user)
        if body.role is not None:
            conn.execute("UPDATE users SET role = ? WHERE id = ?", (body.role, uid))
            # open live connections filter by role (live.visible): use the new one right away
            for c in hub.clients.values():
                if c["id"] == uid:
                    c["role"] = body.role
        if body.disabled is not None:
            conn.execute("UPDATE users SET disabled = ? WHERE id = ?", (int(body.disabled), uid))
            if body.disabled:
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
    return {"ok": True}


@router.delete("/users/{uid}")
def delete_user(uid: int, user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    with transaction(conn):
        _other_user(conn, uid, user)
        conn.execute("DELETE FROM users WHERE id = ?", (uid,))
    return {"ok": True}


@router.post("/users/{uid}/reset")
def reset_link(uid: int, user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    """One-time link to reset the password (valid for 24 hours)."""
    if not row(conn.execute("SELECT id FROM users WHERE id = ?", (uid,))):
        raise HTTPException(404, {"code": "user_not_found"})
    token = secrets.token_urlsafe(24)
    conn.execute("DELETE FROM password_resets WHERE user_id = ?", (uid,))
    conn.execute(
        "INSERT INTO password_resets(token_hash, user_id, expires_at) VALUES (?,?,?)",
        (hash_token(token), uid, iso(now_utc() + timedelta(hours=24))),
    )
    return {"token": token}


class AppSettingsIn(BaseModel):
    instance_name: str | None = Field(default=None, max_length=40)
    default_language: Literal["auto", "de", "en"] | None = None
    accent: str | None = None
    spoolman_url: str | None = Field(default=None, max_length=300)
    price_per_kg: float | None = Field(default=None, ge=0, le=10000)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    price_per_kwh: float | None = Field(default=None, ge=0, le=100)
    detect_url: str | None = Field(default=None, max_length=300)
    detect_token: str | None = Field(default=None, max_length=300)  # "" = delete
    detect_base: str | None = Field(default=None, max_length=300)


@router.get("/settings")
def get_settings(user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    return shown_app_settings(get_app_settings(conn))


@router.put("/settings")
def put_settings(body: AppSettingsIn, user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    values = body.model_dump(exclude_none=True)
    if "accent" in values and values["accent"] not in ACCENTS:
        raise HTTPException(400, {"code": "accent_invalid"})
    if "spoolman_url" in values:
        url = values["spoolman_url"].strip().rstrip("/")
        if url and not re.match(r"^https?://[^\s/]+", url):
            raise HTTPException(400, {"code": "spoolman_url_invalid"})
        values["spoolman_url"] = url.removesuffix("/api/v1")
    for key in ("detect_url", "detect_base"):
        if key in values:
            url = values[key].strip().rstrip("/")
            if url and not re.match(r"^https?://[^\s/]+", url):
                raise HTTPException(400, {"code": "url_invalid"})
            values[key] = url.removesuffix("/p")
    if "detect_token" in values:
        values["detect_token"] = values["detect_token"].strip()
    if "instance_name" in values:
        values["instance_name"] = values["instance_name"].strip() or "Plateful"
    return shown_app_settings(set_app_settings(conn, values))
