"""Live-Kanal (WebSocket /ws): Druckerzustand, Slice- und Warteschlangen-Fortschritt.

In M1 nur das Gerüst: Anmeldung über das Sitzungs-Cookie, Begrüßung mit der Server-Version
(die WebApp lädt sich neu, wenn sie älter ist) und ein Herzschlag. Nach einem Neuladen des
Backends bricht die Verbindung ab, die WebApp verbindet sich neu und sieht die neue Version.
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
            except Exception:  # noqa: BLE001 – Verbindung ist weg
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
