"""Family mode: wish accounts (role requester), rights, wishes, notifications, live filter."""

import asyncio
import json
import re
import sqlite3

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import config, db, live, main, push, wishes
from app.printers.manager import manager

from .fakes import ProtocolCaps
from .test_library import _stl


@pytest.fixture()
def sent(monkeypatch):
    out = []

    async def fake_notify(kind, title, body, url="#/", tag=None, user_id=None, image=None, actions=None, keep=False):
        out.append({"kind": kind, "title": title, "body": body, "user_id": user_id, "url": url})
        return 1

    monkeypatch.setattr(push, "notify", fake_notify)
    return out


def _requester(client, name="mia"):
    code = client.post("/api/admin/invites", json={"note": "Mia", "role": "requester"}).json()["code"]
    other = TestClient(client.app, headers={"X-Plateful": "1"})
    r = other.post(
        "/api/auth/register", json={"username": name, "password": "geheim123", "code": code, "display_name": "Mia"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["user"]["role"] == "requester" and r.json()["user"]["is_requester"] is True
    return other, r.json()["user"]


def _upload(c, name="Drache.stl"):
    r = c.post("/api/files", files={"file": (name, _stl(), "model/stl")})
    assert r.status_code == 200, r.text
    return r.json()


def _job(file_id, status="queued"):
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('U1', 'm', 'moonraker', 'x')"
        ).lastrowid
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, status) VALUES (?, 1, ?, 'm', 'done')",
            (file_id, pid),
        ).lastrowid
        return conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status) VALUES (?, ?, 1, 'x', ?)", (sid, pid, status)
        ).lastrowid, pid
    finally:
        conn.close()


# --- Migration -------------------------------------------------------------------------------------


def test_migration_keeps_accounts(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "plateful.db")
    conn = sqlite3.connect(config.DB_PATH, isolation_level=None)
    for i, sql in enumerate(db.MIGRATIONS, start=1):
        conn.executescript("BEGIN;" + sql + f"; PRAGMA user_version = {i}; COMMIT;")
    conn.execute(
        "INSERT INTO users(id, username, display_name, password_hash, role, settings) "
        "VALUES (1, 'admin', 'A', 'h', 'admin', '{\"theme\":\"dark\"}'), (2, 'anna', '', 'h2', 'user', '{}')"
    )
    conn.execute("INSERT INTO sessions(token_hash, user_id, expires_at) VALUES ('t', 2, '2099-01-01')")
    conn.execute("INSERT INTO invites(code, created_by, role, expires_at) VALUES ('C', 1, 'user', '2099-01-01')")
    conn.execute("INSERT INTO files(id, user_id, name, ext, size, sha256) VALUES (5, 2, 'x.stl', '.stl', 1, 's')")
    conn.close()
    db.migrate()
    db.migrate()
    c = db.connect()
    try:
        assert [tuple(r) for r in c.execute("SELECT id, username, role, settings FROM users ORDER BY id")] == [
            (1, "admin", "admin", '{"theme":"dark"}'),
            (2, "anna", "user", "{}"),
        ]
        # nothing that points to the accounts went missing (foreign keys were off while rebuilding)
        assert c.execute("SELECT user_id FROM sessions").fetchone()[0] == 2
        assert c.execute("SELECT user_id FROM files WHERE id = 5").fetchone()[0] == 2
        assert c.execute("SELECT created_by FROM invites").fetchone()[0] == 1
        assert c.execute("PRAGMA foreign_key_check").fetchall() == []
        c.execute("INSERT INTO users(username, password_hash, role) VALUES ('mia', 'h', 'requester')")
        c.execute("INSERT INTO invites(code, role, expires_at) VALUES ('D', 'requester', '2099-01-01')")
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("INSERT INTO users(username, password_hash, role) VALUES ('x', 'h', 'boss')")
        # deleting an account still cascades (the rebuilt table is referenced again)
        c.execute("DELETE FROM users WHERE id = 2")
        assert c.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    finally:
        c.close()


# --- Rights -----------------------------------------------------------------------------------------


def _api_routes(routes, prefix=""):
    """(method, path) of every API route; newer FastAPI keeps included routers nested."""
    for r in routes:
        if isinstance(r, APIRoute):
            for m in r.methods - {"HEAD", "OPTIONS"}:
                yield m, prefix + r.path
        elif getattr(r, "original_router", None) is not None:
            ctx = getattr(r, "include_context", None)
            yield from _api_routes(r.original_router.routes, prefix + (getattr(ctx, "prefix", "") or ""))


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path)


# Everything a wish account may reach. When a router gets a new route this list (and main.REQUESTER_ALLOWED)
# must be looked at on purpose: the test fails for any route that is open to wish accounts but not listed here.
EXPECTED_OPEN = {
    ("GET", "/api/health"),
    ("GET", "/api/files"),
    ("POST", "/api/files"),
    ("GET", "/api/files/{file_id}"),
    ("GET", "/api/files/{file_id}/model"),
    ("GET", "/api/files/{file_id}/plates/{plate}.png"),
    ("GET", "/api/files/{file_id}/thumb.png"),
    ("GET", "/api/files/{file_id}/scene"),
    ("PATCH", "/api/files/{file_id}"),
    ("DELETE", "/api/files/{file_id}"),
    ("GET", "/api/catalog/colors"),
}
OPEN_PREFIXES = ("/api/auth", "/api/me", "/api/import", "/api/samples", "/api/push", "/api/wishes")


def test_rights_over_all_routes(client, admin):
    req, _ = _requester(client)
    open_, checked = set(), 0
    for method, path in sorted(set(_api_routes(client.app.routes))):
        if not path.startswith("/api/"):
            continue
        if main.requester_allowed(method, _concrete(path)):
            open_.add((method, path))
            continue
        checked += 1
        res = req.request(method, _concrete(path), json={})
        assert res.status_code == 403, (method, path, res.status_code)
        assert res.json()["detail"]["code"] == "requester_forbidden", (method, path)
    assert checked > 80  # printers, jobs, slices, stats, cameras, admin, tokens, profiles, …
    unexpected = {(m, p) for m, p in open_ if (m, p) not in EXPECTED_OPEN and not p.startswith(OPEN_PREFIXES)}
    assert unexpected == set()
    # the library history of a model (printers, costs) stays closed
    assert ("GET", "/api/files/{file_id}/prints") not in open_


def test_rights_other_roles_untouched(client, admin):
    # the admin (and normal users) keep everything
    assert client.get("/api/printers").status_code == 200
    assert client.get("/api/stats").status_code == 200


def test_requester_library_is_own(client, admin):
    req, _ = _requester(client)
    mine = _upload(req, "Mia.stl")
    theirs = _upload(client, "Admin.stl")
    assert [f["name"] for f in req.get("/api/files").json()["files"]] == ["Mia.stl"]
    assert req.get(f"/api/files/{theirs['id']}").status_code == 404
    assert req.get(f"/api/files/{mine['id']}/model").status_code == 200
    # the admin can open the wisher's model (to print it)
    assert client.get(f"/api/files/{mine['id']}").status_code == 200


def test_role_patch_and_invite(client, admin):
    req, u = _requester(client)
    assert client.put(f"/api/admin/users/{u['id']}", json={"role": "user"}).status_code == 200
    assert req.get("/api/printers").status_code == 200
    assert client.put(f"/api/admin/users/{u['id']}", json={"role": "requester"}).status_code == 200
    assert req.get("/api/printers").status_code == 403
    assert client.post("/api/admin/invites", json={"role": "boss"}).status_code == 422
    invites = client.get("/api/admin/invites").json()
    assert invites[0]["role"] == "requester"


# --- Wishes -------------------------------------------------------------------------------------


def test_wish_lifecycle(client, admin, sent):
    req, u = _requester(client)
    f = _upload(req)
    r = req.post(
        "/api/wishes",
        json={
            "file_id": f["id"],
            "copies": 2,
            "note": "in Blau bitte",
            "colors": [{"color": "0055ff", "material": "PLA"}],
        },
    )
    assert r.status_code == 201, r.text
    w = r.json()
    assert w["status"] == "open" and w["colors"] == [{"color": "#0055FF", "material": "PLA"}] and w["from"] == "Mia"
    assert "job_id" not in w  # wish accounts don't see job ids
    # the admin gets a notification, the wisher not
    assert sent == [
        {
            "kind": "wish",
            "title": "Neuer Druckwunsch von Mia",
            "body": "„Drache“ ×2: in Blau bitte",
            "user_id": admin["id"],
            "url": "#/wishes",
        }
    ]
    assert client.get("/api/wishes/summary").json() == {"open": 1, "requesters": 1, "total": 1}
    assert [x["id"] for x in client.get("/api/wishes").json()["wishes"]] == [w["id"]]
    assert req.get("/api/wishes/summary").json()["open"] == 1
    # only the admin decides
    assert req.post(f"/api/wishes/{w['id']}/approve", json={}).status_code == 403
    # approving on the print page links the job: from then on the wish follows it
    jid, _ = _job(f["id"], "queued")
    sent.clear()
    r = client.post(f"/api/wishes/{w['id']}/approve", json={"job_id": jid})
    assert r.json()["status"] == "queued" and r.json()["job_id"] == jid
    assert sent[0]["user_id"] == u["id"] and "Warteschlange" in sent[0]["body"]
    asyncio.run(wishes.on_live({"type": "job", "job": {"id": jid, "status": "printing"}}))
    assert req.get(f"/api/wishes/{w['id']}").json()["status"] == "printing"
    asyncio.run(wishes.on_live({"type": "job", "job": {"id": jid, "status": "printing"}}))  # no change, no note
    asyncio.run(wishes.on_live({"type": "job", "job": {"id": jid, "status": "done"}}))
    assert req.get(f"/api/wishes/{w['id']}").json()["status"] == "done"
    assert [s["body"] for s in sent] == [
        "„Drache“ ist in der Warteschlange.",
        "„Drache“ wird gerade gedruckt.",
        "„Drache“ ist fertig!",
    ]
    assert all(s["user_id"] == u["id"] for s in sent)
    # done is final
    assert client.post(f"/api/wishes/{w['id']}/decline", json={"note": "x"}).status_code == 409
    assert client.get("/api/wishes/summary").json()["open"] == 0


def test_failed_job_sends_wish_back(client, admin, sent):
    req, _ = _requester(client)
    f = _upload(req)
    w = req.post("/api/wishes", json={"file_id": f["id"]}).json()
    jid, _ = _job(f["id"], "printing")
    assert client.post(f"/api/wishes/{w['id']}/approve", json={"job_id": jid}).json()["status"] == "printing"
    asyncio.run(wishes.on_live({"type": "job", "job": {"id": jid, "status": "failed"}}))
    assert req.get(f"/api/wishes/{w['id']}").json()["status"] == "approved"
    # the admin links the next try
    jid2, _ = _job(f["id"], "queued")
    assert client.post(f"/api/wishes/{w['id']}/approve", json={"job_id": jid2}).json()["status"] == "queued"


def test_decline_and_cancel(client, admin, sent):
    req, u = _requester(client)
    f = _upload(req)
    a = req.post("/api/wishes", json={"file_id": f["id"]}).json()
    b = req.post("/api/wishes", json={"file_id": f["id"]}).json()
    sent.clear()
    r = client.post(f"/api/wishes/{a['id']}/decline", json={"note": "Zu groß für den Drucker"})
    assert r.json()["status"] == "declined"
    assert req.get(f"/api/wishes/{a['id']}").json()["decision_note"] == "Zu groß für den Drucker"
    assert sent == [
        {
            "kind": "wish",
            "title": "Dein Druckwunsch",
            "body": "„Drache“ wurde abgelehnt. Zu groß für den Drucker",
            "user_id": u["id"],
            "url": "#/wishes",
        }
    ]
    assert req.post(f"/api/wishes/{a['id']}/cancel").status_code == 409
    assert req.post(f"/api/wishes/{b['id']}/cancel").json()["status"] == "cancelled"
    assert client.post(f"/api/wishes/{b['id']}/approve", json={}).status_code == 409
    # approving without a job: approved, the admin prints later
    c = req.post("/api/wishes", json={"file_id": f["id"]}).json()
    assert client.post(f"/api/wishes/{c['id']}/approve").json()["status"] == "approved"


def test_wish_needs_own_file_and_limits(client, admin, sent):
    req, _ = _requester(client)
    req2, _ = _requester(client, "tom")
    f = _upload(req)
    assert req2.post("/api/wishes", json={"file_id": f["id"]}).status_code == 404
    assert req.post("/api/wishes", json={"file_id": f["id"], "copies": 0}).status_code == 422
    assert req.post("/api/wishes", json={"file_id": f["id"], "copies": 21}).status_code == 422
    assert req.post("/api/wishes", json={"file_id": f["id"], "colors": [{"color": "blau"}]}).status_code == 422
    w = req.post("/api/wishes", json={"file_id": f["id"]}).json()
    # others' wishes stay hidden
    assert req2.get(f"/api/wishes/{w['id']}").status_code == 404
    assert req2.get("/api/wishes").json()["wishes"] == []
    assert req2.post(f"/api/wishes/{w['id']}/cancel").status_code == 404


def test_catalog_colors(client, admin):
    class A(ProtocolCaps):
        state = {
            "tools": [
                {"index": 0, "type": "PLA", "color": "ff0000", "loaded": True},
                {"index": 1, "type": "PLA", "color": "#FF0000"},  # same colour in a second slot
                {"index": 2, "type": "PETG", "color": "00ff00", "empty": True},
                {"index": 3, "type": "PETG", "color": ""},
            ]
        }

        def camera(self):
            return None

    manager.adapters[901] = A()
    manager.rows[901] = {
        "id": 901,
        "name": "Geheimer Name",
        "model": "m",
        "protocol": "moonraker",
        "host": "x",
        "settings": {},
    }
    try:
        req, _ = _requester(client)
        r = req.get("/api/catalog/colors").json()
        assert r == {"colors": [{"color": "#FF0000", "material": "PLA"}]}
        assert "Geheimer" not in json.dumps(r)
    finally:
        manager.adapters.pop(901)
        manager.rows.pop(901)


# --- Notifications and live channel -------------------------------------------------------------


def test_push_for_everyone_skips_requesters(client, admin, monkeypatch):
    req, u = _requester(client)
    conn = db.connect()
    try:
        for uid, ep in ((admin["id"], "https://push/a"), (u["id"], "https://push/m")):
            conn.execute("INSERT INTO push_subs(user_id, endpoint, p256dh, auth) VALUES (?,?, 'p', 'a')", (uid, ep))
    finally:
        conn.close()
    got = []
    monkeypatch.setattr(push, "public_key", lambda: "k")
    monkeypatch.setattr(push, "_send_one", lambda sub, payload: got.append(sub["endpoint"]) or 201)
    assert asyncio.run(push.notify("finished", "U1: fertig", "x")) == 1
    assert got == ["https://push/a"]
    got.clear()
    assert asyncio.run(push.notify("wish", "Dein Druckwunsch", "x", user_id=u["id"])) == 1
    assert got == ["https://push/m"]
    # kept notices (Android): printer events not for the wish account, its own yes
    notes = req.get("/api/push/notices", params={"after": 0}).json()["notices"]
    assert [n["title"] for n in notes] == ["Dein Druckwunsch"]
    assert len(client.get("/api/push/notices", params={"after": 0}).json()["notices"]) == 1
    assert "wish" in push.KINDS


def test_live_filter():
    class WS:
        def __init__(self):
            self.got = []

        async def send_text(self, data):
            self.got.append(json.loads(data)["type"])

    hub = live.Hub()
    a, m, o = WS(), WS(), WS()
    hub.clients = {a: {"id": 1, "role": "admin"}, m: {"id": 2, "role": "requester"}, o: {"id": 3, "role": "requester"}}
    for msg in (
        {"type": "printer", "printer": {"id": 1}},
        {"type": "job", "job": {"id": 1}},
        {"type": "slice"},
        {"type": "maintenance"},
        {"type": "wish", "wish": {"user_id": 2}},
    ):
        asyncio.run(hub.broadcast(msg))
    assert a.got == ["printer", "job", "slice", "maintenance", "wish"]
    assert m.got == ["wish"]
    assert o.got == []


def test_websocket_requester(client, admin):
    req, _ = _requester(client)
    with req.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "hello"
    assert [c["role"] for c in live.hub.clients.values()] == []
