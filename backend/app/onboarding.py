"""Setup assistant after the first start: find a printer, connect it, check it, choose the plate, test print.

The assistant itself lives in the web app (components/onboarding/). The server gives it what it needs in one
call and remembers how far the admin got, in the account settings (`users.settings.onboarding`), so it can be
continued on another device. No table of its own, no migration.
"""

from __future__ import annotations

import json
import sqlite3

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from . import detect, push, samples
from .auth import admin_user
from .db import get_db
from .printers.manager import manager

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])

STEPS = ("search", "connect", "check", "plate", "test", "done")
# test print: small and quick first, the first available one otherwise
TEST_SAMPLES = ("orca-cube", "voron-cube", "benchy")


def _settings(user: dict) -> dict:
    try:
        s = json.loads(user.get("settings") or "{}")
    except ValueError:
        s = {}
    return s if isinstance(s, dict) else {}


def clean_state(v) -> dict:
    """Saved progress: {step, printer_id, done}; anything unknown becomes the start."""
    v = v if isinstance(v, dict) else {}
    step = v.get("step") if v.get("step") in STEPS else "search"
    pid = v.get("printer_id")
    pid = pid if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 else None
    return {"step": step, "printer_id": pid, "done": bool(v.get("done"))}


def _state(user: dict) -> dict:
    st = clean_state(_settings(user).get("onboarding"))
    # the printer was removed in the meantime: start again at the search
    if st["printer_id"] is not None and manager.public(st["printer_id"]) is None:
        st = {**st, "printer_id": None, "step": "search" if st["step"] != "done" else "done"}
    return st


@router.get("")
def get_onboarding(user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    avail = samples.available()
    ids = [s.id for s in avail]
    suggested = next((i for i in TEST_SAMPLES if i in ids), ids[0] if ids else None)
    try:
        push_ok = push.public_key() is not None
    except Exception:  # noqa: BLE001 – broken key file: no push, the assistant still works
        push_ok = False
    return {
        "step": _state(user),
        "printers": [
            {
                "id": p["id"],
                "name": p["name"],
                "model": p["model"],
                "protocol": p["protocol"],
                "host": p["host"],
                "serial": p["serial"],
            }
            for p in manager.all_public()
        ],
        "samples": [{"id": s.id, "title": s.title} for s in avail],
        "sample": suggested,
        "push": push_ok,
        "detect_configured": bool(detect.config(conn)["url"]),
    }


class StepIn(BaseModel):
    step: str = Field(pattern="^(" + "|".join(STEPS) + ")$")
    printer_id: int | None = Field(default=None, ge=1)
    done: bool = False


@router.put("")
def put_onboarding(body: StepIn, user: dict = Depends(admin_user), conn: sqlite3.Connection = Depends(get_db)):
    settings = _settings(user)
    settings["onboarding"] = clean_state(body.model_dump())
    conn.execute("UPDATE users SET settings = ? WHERE id = ?", (json.dumps(settings), user["id"]))
    return {"step": settings["onboarding"]}
