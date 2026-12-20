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


SEND_TIMEOUT = 2  # seconds a client may take for one message before it is dropped


class Hub:
    def __init__(self) -> None:
        self.clients: dict[WebSocket, dict] = {}  # connection → {"id", "role"} of its account
        self.listeners: list = []  # async fn(msg) before each broadcast (e.g. wishes follow their job)

    async def broadcast(self, msg: dict) -> None:
        for fn in list(self.listeners):
            try:
                await fn(msg)
            except Exception:  # noqa: BLE001 – boundary: a listener must not stop the broadcast
                log.exception("live listener")
        targets = [ws for ws, user in list(self.clients.items()) if visible(msg, user)]
        if not targets:
            return
        data = json.dumps(msg)
        # all clients at once, each with a time limit: a phone in a dead spot doesn't hold up the others
        ok = await asyncio.gather(*(self._send(ws, data) for ws in targets))
        for ws, sent in zip(targets, ok):
            if not sent:
                self.drop(ws)

    @staticmethod
    async def _send(ws: WebSocket, data: str) -> bool:
        try:
            await asyncio.wait_for(ws.send_text(data), SEND_TIMEOUT)
            return True
        except Exception:  # noqa: BLE001 – too slow or the connection is gone
            return False

    def drop(self, ws: WebSocket) -> None:
        """Forget a client and close its connection in the background (the web app reconnects and gets a fresh
        state; a half-sent message can't be continued anyway)."""
        if self.clients.pop(ws, None) is None:
            return
        log.info("live: dropping a slow or closed client")
        task = asyncio.get_running_loop().create_task(_close(ws))
        _closing.add(task)  # keep a reference until it is done
        task.add_done_callback(_closing.discard)


_closing: set[asyncio.Task] = set()


async def _close(ws: WebSocket) -> None:
    try:
        await asyncio.wait_for(ws.close(code=1013), SEND_TIMEOUT)
    except Exception:  # noqa: BLE001 – the connection is already gone or hangs: nothing left to close
        pass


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
                msg: str | None = await asyncio.wait_for(ws.receive_text(), timeout=HEARTBEAT)
            except TimeoutError:
                msg = None
            if ws not in hub.clients:
                # the hub dropped this client (too slow, e.g. Wi-Fi gone for a moment) and gets no more events
                # to it. Without this the connection could live on after the network is back, answering pings
                # and sending heartbeats but no printer state: end it, the web app reconnects and loads fresh.
                await _close(ws)
                return
            if msg == "ping":
                await ws.send_text("pong")
            elif msg is None:
                await ws.send_json({"type": "heartbeat"})
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.pop(ws, None)
