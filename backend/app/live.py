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


class Hub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    async def broadcast(self, msg: dict) -> None:
        data = json.dumps(msg)
        for ws in list(self.clients):
            try:
                await ws.send_text(data)
            except Exception:  # noqa: BLE001 – the connection is gone
                self.clients.discard(ws)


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
    hub.clients.add(ws)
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
        hub.clients.discard(ws)
