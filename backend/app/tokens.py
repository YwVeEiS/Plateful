"""Access tokens per account, e.g. for home automation or the MCP server.
The token is shown only once when created; only its hash is stored."""

from __future__ import annotations

import secrets
import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .auth import TOKEN_PREFIX, current_user, hash_token
from .db import get_db, row, rows, transaction

router = APIRouter(prefix="/api/tokens", tags=["tokens"])


def public(r: dict) -> dict:
    return {
        "id": r["id"],
        "name": r["name"],
        "prefix": r["prefix"],
        "created_at": r["created_at"],
        "last_used": r["last_used"],
    }


@router.get("")
def list_tokens(user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    return {
        "tokens": [
            public(r)
            for r in rows(conn.execute("SELECT * FROM api_tokens WHERE user_id = ? ORDER BY id DESC", (user["id"],)))
        ]
    }


class TokenIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


@router.post("")
def create_token(body: TokenIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    if conn.execute("SELECT COUNT(*) FROM api_tokens WHERE user_id = ?", (user["id"],)).fetchone()[0] >= 20:
        raise HTTPException(409, {"code": "too_many_tokens"})
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    with transaction(conn):
        cur = conn.execute(
            "INSERT INTO api_tokens(user_id, name, token_hash, prefix) VALUES (?,?,?,?)",
            (user["id"], body.name.strip(), hash_token(token), token[:10]),
        )
    r = row(conn.execute("SELECT * FROM api_tokens WHERE id = ?", (cur.lastrowid,)))
    return {**public(r), "token": token}


@router.delete("/{token_id}")
def delete_token(token_id: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    with transaction(conn):
        conn.execute("DELETE FROM api_tokens WHERE id = ? AND user_id = ?", (token_id, user["id"]))
    return {"ok": True}
