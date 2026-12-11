"""Live channel (WebSocket /ws): printer state, slice and queue progress.

In M1 only the skeleton: sign-in via the session cookie, a greeting with the server version
(the web app reloads if it is older) and a heartbeat. After the backend reloads
the connection drops, the web app reconnects and sees the new version.
"""
import asyncio
import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from . import current_version, db
from .auth import session_user

log = logging.getLogger("plateful.live")
router = APIRouter()
HEARTBEAT = 25


def visible(msg: dict, user: dict) -> bool:
    """Whether a message may go to this account. Wish accounts (role requester) get no printer, camera, job or
    slice events at all, only events of their own wishes."""
    if user.get("role") != "requester":
        return True
    return msg.get("type") == "wish" and (msg.get("wish") or {}).get("user_id") == user.get("id")


class Hub:
    def __init__(self) -> None:
        self.clients: dict[WebSocket, dict] = {}   # connection → {"id", "role"} of its account
        self.listeners: list = []   # async fn(msg) before each broadcast (e.g. wishes follow their job)

    async def broadcast(self, msg: dict) -> None:
        for fn in list(self.listeners):
            try:
                await fn(msg)
            except Exception:  # noqa: BLE001
                log.exception("live listener")
        data = json.dumps(msg)
        for ws, user in list(self.clients.items()):
            if not visible(msg, user):
                continue
            try:
                await ws.send_text(data)
            except Exception:  # noqa: BLE001 – the connection is gone
                self.clients.pop(ws, None)


hub = Hub()


@router.websocket("/ws")
async def live(ws: WebSocket):
    conn = db.connect()
    try:
        user = session_user(ws, conn)
    finally:
        conn.close()
    if not user:
        await ws.close(code=4401)
        return
    await ws.accept()
    hub.clients[ws] = {"id": user["id"], "role": user["role"]}
    try:
        await ws.send_json({"type": "hello", "version": current_version()})
        while True:
            try:
                msg = await asyncio.wait_for(ws.receive_text(), timeout=HEARTBEAT)
                if msg == "ping":
                    await ws.send_text("pong")
            except asyncio.TimeoutError:
                await ws.send_json({"type": "heartbeat"})
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.pop(ws, None)
