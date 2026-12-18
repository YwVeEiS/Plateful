"""Slicing on the device (engine/device.py): the job package for the app and its result."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from .. import config
from ..auth import current_user
from ..db import get_db
from ..engine import device
from ..store import own_slice as _get_slice

router = APIRouter(prefix="/api", tags=["printing"])


def _device_slice(conn, sid: int, user: dict) -> Path:
    r = _get_slice(conn, sid, user)
    w = config.SLICES_DIR / str(r["id"])
    if r["status"] != "device" or not device.waiting(w):
        raise HTTPException(409, {"code": "device_not_waiting"})
    return w


@router.get("/slices/{sid}/device-job")
def device_job(sid: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    w = _device_slice(conn, sid, user)
    return Response(device.job_zip(w), media_type="application/zip")


@router.get("/slices/{sid}/device-job-lean")
def device_job_lean(sid: int, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)):
    """Server: the package without the meshes the device already has (device.job_zip_lean)."""
    return Response(device.job_zip_lean(_device_slice(conn, sid, user)), media_type="application/zip")


@router.post("/slices/{sid}/device-result")
async def device_result(
    sid: int, request: Request, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    w = _device_slice(conn, sid, user)
    data = await request.body()
    if len(data) > device.MAX_ZIP:
        raise HTTPException(413, {"code": "device_zip_too_big"})
    await device.accept_async(w, data)
    return {"ok": True}


class DeviceFailIn(BaseModel):
    code: str = "device_failed"
    detail: str = ""


@router.post("/slices/{sid}/device-fail")
def device_fail(
    sid: int, body: DeviceFailIn, user: dict = Depends(current_user), conn: sqlite3.Connection = Depends(get_db)
):
    w = _device_slice(conn, sid, user)
    device.fail(w, body.code, body.detail)
    return {"ok": True}
