"""Live hub with slow clients, one session lookup per request (main.Gate), wishes only follow status changes."""

import asyncio
import sqlite3
import time

import pytest

from app import auth, db, live, wishes

from .test_family import _job, _requester, _upload

# --- Hub: slow clients don't hold up the others -------------------------------------------------------


class _Client:
    def __init__(self, hang=False, broken=False):
        self.hang, self.broken = hang, broken
        self.got, self.closed = [], None

    async def send_text(self, data):
        if self.broken:
            raise RuntimeError("gone")
        if self.hang:
            await asyncio.sleep(3600)
        self.got.append(data)

    async def close(self, code=1000):
        self.closed = code


def test_broadcast_drops_hanging_client(monkeypatch):
    monkeypatch.setattr(live, "SEND_TIMEOUT", 0.2)
    hang, broken, ok = _Client(hang=True), _Client(broken=True), _Client()
    hub = live.Hub()
    hub.clients = {hang: {"id": 1, "role": "admin"}, broken: {"id": 2, "role": "admin"}, ok: {"id": 3, "role": "admin"}}

    async def run():
        t = time.perf_counter()
        await hub.broadcast({"type": "printer", "printer": {"id": 1}})
        took = time.perf_counter() - t
        await asyncio.sleep(0.05)  # the background close
        return took

    took = asyncio.run(run())
    assert took < 1  # bounded by SEND_TIMEOUT, not by the hanging client
    assert len(ok.got) == 1
    assert list(hub.clients) == [ok]
    assert hang.closed == 1013 and broken.closed == 1013


def test_broadcast_sends_in_parallel(monkeypatch):
    """Several slow (but not hanging) clients: the broadcast takes as long as the slowest, not the sum."""
    monkeypatch.setattr(live, "SEND_TIMEOUT", 1)

    class Slow(_Client):
        async def send_text(self, data):
            await asyncio.sleep(0.3)
            self.got.append(data)

    clients = [Slow() for _ in range(5)]
    hub = live.Hub()
    hub.clients = {c: {"id": i, "role": "admin"} for i, c in enumerate(clients)}
    t = time.perf_counter()
    asyncio.run(hub.broadcast({"type": "spools"}))
    assert time.perf_counter() - t < 1
    assert all(len(c.got) == 1 for c in clients) and len(hub.clients) == 5


# --- One session lookup and one connection per request ----------------------------------------------------


@pytest.fixture()
def counted(monkeypatch):
    seen = {"connect": [], "session": 0}
    connect, session_user = db.connect, auth.session_user

    def c():
        conn = connect()
        seen["connect"].append(conn)
        return conn

    def s(*a, **k):
        seen["session"] += 1
        return session_user(*a, **k)

    monkeypatch.setattr(db, "connect", c)
    monkeypatch.setattr(auth, "session_user", s)
    return seen


def _closed(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("SELECT 1")
        return False
    except sqlite3.ProgrammingError:
        return True


def test_one_session_lookup_per_request(client, admin, counted):
    r = client.get("/api/printers")  # not on the requester allow list: the middleware looks the session up
    assert r.status_code == 200
    assert counted["session"] == 1
    assert len(counted["connect"]) == 1  # get_db took over the middleware's connection
    assert all(_closed(c) for c in counted["connect"])
    assert r.headers["cache-control"] == "no-store"


def test_allowed_path_looks_up_in_dependency(client, admin, counted):
    r = client.get("/api/me")  # allowed for everyone: no lookup in the middleware, current_user does it once
    assert r.status_code == 200 and counted["session"] == 1 and len(counted["connect"]) == 1


def test_unused_connection_is_closed(client, admin, counted):
    r = client.get("/api/does-not-exist")  # no endpoint takes the connection over
    assert r.status_code == 404
    assert counted["session"] == 1 and len(counted["connect"]) == 1
    assert _closed(counted["connect"][0])


def test_not_signed_in_still_401(client, admin, counted):
    from fastapi.testclient import TestClient

    anon = TestClient(client.app, headers={"X-Plateful": "1"})
    r = anon.get("/api/printers")
    assert r.status_code == 401 and r.json()["detail"]["code"] == "not_logged_in"
    assert counted["session"] == 1  # "nobody" is remembered too, not looked up again


def test_requester_blocked_with_one_lookup(client, admin, counted):
    mia, _ = _requester(client)
    counted["session"], counted["connect"][:] = 0, []
    r = mia.get("/api/printers")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "requester_forbidden"
    assert r.headers["cache-control"] == "no-store"
    assert counted["session"] == 1 and len(counted["connect"]) == 1 and _closed(counted["connect"][0])


def test_csrf_and_streams_untouched(client, admin):
    from fastapi.testclient import TestClient

    bare = TestClient(client.app)
    bare.cookies = client.cookies
    r = bare.post("/api/printers", json={})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "csrf_header_missing"
    # non-API paths get no Cache-Control from the gate
    assert "no-store" not in (client.get("/nope").headers.get("cache-control") or "")


# --- Wishes follow their job: database only on a status change ------------------------------------------


def test_wishes_on_live_only_on_status_change(client, admin, counted, monkeypatch):
    monkeypatch.setattr(wishes, "_notify", lambda *a, **k: asyncio.sleep(0))
    mia, _ = _requester(client)
    f = _upload(mia)
    jid, _ = _job(f["id"], "queued")
    counted["connect"][:] = []
    for _ in range(20):  # progress messages of the same status
        asyncio.run(wishes.on_live({"type": "job", "job": {"id": jid, "status": "printing", "progress": 0.1}}))
    assert len(counted["connect"]) == 1
    asyncio.run(wishes.on_live({"type": "job", "job": {"id": jid, "status": "done"}}))
    assert len(counted["connect"]) == 2


# --- A client the hub dropped doesn't live on as a connection without events ---------------------------------


def test_dropped_client_connection_ends(client, admin):
    """The hub drops a client whose sends time out (Wi-Fi gone for a moment). Its close may not get through then;
    if the network comes back, the old connection must not go on answering pings without ever getting printer
    events again: the server ends it at the next message, so the web app reconnects and loads fresh."""
    from starlette.websockets import WebSocketDisconnect

    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "hello"
        ws.send_text("ping")
        assert ws.receive_text() == "pong"
        assert len(live.hub.clients) == 1
        live.hub.clients.clear()  # what Hub.drop does when the close doesn't get through
        ws.send_text("ping")
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()


def test_heartbeat_ends_dropped_client_without_messages(client, admin, monkeypatch):
    """Same without anything from the client: at the next heartbeat the connection ends instead."""
    from starlette.websockets import WebSocketDisconnect

    monkeypatch.setattr(live, "HEARTBEAT", 0.2)
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "hello"
        assert ws.receive_json()["type"] == "heartbeat"
        live.hub.clients.clear()
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()
