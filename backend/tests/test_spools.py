"""Spools: Spoolman is faked in memory."""

import asyncio
import json

import pytest

from app import db, spools
from app.printers.manager import manager

from .fakes import ProtocolCaps


class FakeSpoolman:
    def __init__(self):
        self.vendor, self.filament, self.spool = [], [], []
        self.used = []

    async def req(self, sm, method, path, **kw):
        parts = path.strip("/").split("/")
        kind = parts[0]
        if method == "GET" and kind == "setting":
            return {"value": json.dumps("EUR")}
        store = getattr(self, kind)
        if method == "GET":
            return [dict(x) for x in store]
        if method == "POST":
            data = dict(kw["json"])
            data["id"] = len(store) + 1
            if kind == "filament":
                vid = data.pop("vendor_id")
                data["vendor"] = next(v for v in self.vendor if v["id"] == vid)
            if kind == "spool":
                fid = data.pop("filament_id")
                data["filament"] = next(f for f in self.filament if f["id"] == fid)
                data.setdefault("remaining_weight", data["initial_weight"])
                data["used_weight"] = data["initial_weight"] - data["remaining_weight"]
                data.setdefault("archived", False)
            store.append(data)
            return dict(data)
        oid = int(parts[1])
        obj = next(x for x in store if x["id"] == oid)
        if method == "PATCH":
            obj.update(kw["json"])
            return dict(obj)
        if method == "PUT" and parts[2] == "use":
            g = kw["json"]["use_weight"]
            obj["remaining_weight"] -= g
            obj["used_weight"] += g
            self.used.append((oid, g))
            return dict(obj)
        raise AssertionError(path)


class FakeAdapter(ProtocolCaps):
    def __init__(self, tools):
        self.state = {"status": "idle", "tools": tools}
        self.linked = []

    def camera(self):
        return None

    async def link_spool(self, index, spool_id):
        self.linked.append((index, spool_id))


@pytest.fixture()
def fake(client, admin, monkeypatch):
    f = FakeSpoolman()

    async def req(sm, method, path, **kw):
        return await f.req(sm, method, path, **kw)

    monkeypatch.setattr(spools.Spoolman, "_req", req)
    spools._forget()
    r = client.put("/api/admin/settings", json={"spoolman_url": "http://spoolman.test:7912/", "price_per_kg": 20})
    assert r.status_code == 200 and r.json()["spoolman_url"] == "http://spoolman.test:7912"
    yield f
    manager.adapters.clear()
    manager.rows.clear()
    manager.spool_links.clear()


def _printer(protocol, tools):
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('P', 'm', ?, 'x')", (protocol,)
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    manager.rows[pid] = {"id": pid, "name": "P", "model": "m", "protocol": protocol, "host": "x", "settings": {}}
    manager.adapters[pid] = FakeAdapter(tools)
    return pid


BAMBU_TOOL = {
    "index": 0,
    "label": "A1",
    "type": "PLA",
    "sub_type": "PLA Basic",
    "vendor": "Bambu Lab",
    "color": "#FF0000",
    "empty": False,
    "remain": 50,
    "uuid": "ABCDEF0123",
    "weight": 1000,
}


def test_bambu_spool_created_once(fake):
    pid = _printer("bambu", [BAMBU_TOOL])
    asyncio.run(spools.sync_printer(pid, [BAMBU_TOOL]))
    asyncio.run(spools.sync_printer(pid, [BAMBU_TOOL]))
    assert len(fake.spool) == 1 and len(fake.filament) == 1 and len(fake.vendor) == 1
    s = fake.spool[0]
    assert s["remaining_weight"] == 500 and json.loads(s["extra"]["card_uids"]) == "ABCDEF0123"
    assert manager.spool_links[pid] == {0: 1}
    assert fake.filament[0]["name"] == "PLA Basic" and fake.filament[0]["color_hex"] == "FF0000"


def test_u1_card_links_channel(fake):
    tool = {
        "index": 2,
        "label": "3",
        "type": "PLA",
        "sub_type": "",
        "vendor": "AC",
        "color": "#212721",
        "empty": False,
        "remain": None,
        "card_uid": "53BF8E50330001",
        "spool_id": None,
    }
    pid = _printer("moonraker", [tool])
    asyncio.run(spools.sync_printer(pid, [tool]))
    assert manager.adapters[pid].linked == [(2, 1)]
    assert fake.vendor[0]["name"] == "Anycubic"
    listed = asyncio.run(_list())
    assert listed[0]["needs_check"] is True  # U1 cards don't report a remaining amount


async def _list():
    spools._forget()
    conn = db.connect()
    try:
        meta = spools._meta(conn)
    finally:
        conn.close()
    return [spools.public_spool(s, meta.get(s["id"])) for s in await spools.all_spools()]


def test_record_job_books_bambu(fake, client):
    tool2 = dict(BAMBU_TOOL, index=1, label="A2", uuid="99", color="#00FF00")
    pid = _printer("bambu", [BAMBU_TOOL, tool2])
    asyncio.run(spools.sync_printer(pid, [BAMBU_TOOL, tool2]))
    fake.spool[0]["price"] = 30.0  # 30 € for 1000 g
    conn = db.connect()
    try:
        fid = conn.execute(
            "INSERT INTO files(user_id, name, ext, size, sha256) VALUES (1, 'x.stl', '.stl', 1, 'x')"
        ).lastrowid
        sid = conn.execute(
            "INSERT INTO slices(file_id, printer_id, model, status, result) VALUES (?, ?, 'm', 'done', ?)",
            (fid, pid, json.dumps({"grams": [10.0, 4.0]})),
        ).lastrowid
        jid = conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, name, status, mapping) VALUES (?, ?, 'x', 'done', ?)",
            (sid, pid, json.dumps([0, 1])),
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    asyncio.run(spools.record_job(jid, 1.0))
    asyncio.run(spools.record_job(jid, 1.0))  # not twice
    assert fake.used == [(1, 10.0), (2, 4.0)]
    conn = db.connect()
    try:
        u = [dict(r) for r in conn.execute("SELECT spool_id, grams, cost, booked FROM spool_usage ORDER BY id")]
    finally:
        conn.close()
    assert u == [
        {"spool_id": 1, "grams": 10.0, "cost": 0.3, "booked": 1},
        {"spool_id": 2, "grams": 4.0, "cost": 0.08, "booked": 1},
    ]


def test_api_list_patch_assign(fake, client):
    tool = {"index": 0, "label": "1", "type": "PETG", "color": "#FFFFFF", "empty": False, "spool_id": None}
    pid = _printer("bambu", [tool])
    r = client.post(
        "/api/spools", json={"vendor": "Sunlu", "material": "petg", "color": "#ffffff", "weight": 1000, "price": 18}
    )
    assert r.status_code == 201, r.text
    spool_id = r.json()["id"]
    r = client.patch(f"/api/spools/{spool_id}", json={"remaining_weight": 250})
    assert r.json()["remaining_weight"] == 250 and r.json()["percent"] == 25
    assert (
        client.put("/api/spools/assign", json={"printer_id": pid, "tool": 0, "spool_id": spool_id}).status_code == 200
    )
    data = client.get("/api/spools").json()
    assert data["configured"] and data["currency"] == "EUR"
    sp = data["spools"][0]
    assert sp["vendor"] == "Sunlu" and sp["material"] == "PETG" and sp["loaded"][0]["printer_id"] == pid
    # another spool in the slot (other colour) → the assignment no longer applies
    other = dict(tool, color="#000000")
    asyncio.run(spools.sync_printer(pid, [other]))
    assert manager.spool_links[pid] == {}


def test_not_configured(client, admin):
    assert client.get("/api/spools").json()["configured"] is False
    assert client.put("/api/admin/settings", json={"spoolman_url": "ftp://x"}).status_code == 400


def test_loaded_where_prefers_card(fake):
    tools = [
        {"index": 2, "label": "3", "empty": False, "card_uid": "AA", "spool_id": 3},
        {"index": 3, "label": "4", "empty": False, "card_uid": None, "spool_id": 3},
        {"index": 1, "label": "2", "empty": True, "spool_id": 5},
    ]
    pid = _printer("moonraker", tools)
    where = spools.loaded_where()
    assert [x["label"] for x in where[3]] == ["3"] and 5 not in where and pid
