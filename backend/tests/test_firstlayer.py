"""Look at the first layer (B7): off by default, account setting and per print, once per print after layer 1."""
import asyncio
import json
import time

import pytest

from app import db, detect, firstlayer, push
from app.printers.manager import manager


class FakeAdapter:
    def __init__(self):
        self.state = {"status": "printing", "job_file": "plate_7.gcode", "layer": 1, "layers": 100}


@pytest.fixture()
def printer(client, admin, monkeypatch):
    conn = db.connect()
    try:
        pid = conn.execute("INSERT INTO printers(name, model, protocol, host) VALUES ('U1', 'm', 'moonraker', 'x')"
                           ).lastrowid
        fid = conn.execute("INSERT INTO files(user_id, name, ext, size, sha256) VALUES (1, 'a.stl', '.stl', 1, 'x')"
                           ).lastrowid
        sid = conn.execute("INSERT INTO slices(file_id, user_id, printer_id, model, status, result, params) "
                           "VALUES (?, 1, ?, 'm', 'done', '{}', '{}')", (fid, pid)).lastrowid
        conn.commit()
    finally:
        conn.close()
    a = FakeAdapter()
    manager.adapters[pid] = a
    manager.rows[pid] = {"id": pid, "name": "U1", "settings": {}}
    sent = []

    async def fake_notify(kind, title, body, url="#/", tag=None, user_id=None, image=None, actions=None, keep=False):
        sent.append({"kind": kind, "title": title, "url": url, "user_id": user_id, "image": image})
        return 1

    snaps = {"jpg": b"\xff\xd8jpg"}

    async def fake_snap(printer_id):
        return snaps["jpg"]

    monkeypatch.setattr(push, "notify", fake_notify)
    monkeypatch.setattr(detect, "snapshot", fake_snap)
    firstlayer._taken.clear()
    yield pid, sid, a, sent, snaps
    manager.adapters.pop(pid, None)
    manager.rows.pop(pid, None)


def _job(pid, sid, options=None, remote="plate_7.gcode"):
    conn = db.connect()
    try:
        jid = conn.execute("INSERT INTO jobs(slice_id, printer_id, user_id, name, status, options, remote_file) "
                           "VALUES (?, ?, 1, 'x', 'printing', ?, ?)",
                           (sid, pid, json.dumps(options or {}), remote)).lastrowid
        conn.commit()
    finally:
        conn.close()
    return jid


def _layer(pid, a, frm, to, status="printing"):
    prev = {**a.state, "layer": frm}
    a.state = {**a.state, "layer": to, "status": status}
    asyncio.run(firstlayer.on_printer_change(pid, prev, a.state))


def test_off_by_default(printer):
    pid, sid, a, sent, _ = printer
    _job(pid, sid)
    _layer(pid, a, 1, 2)
    assert sent == []


def test_per_print_option_once(client, printer):
    pid, sid, a, sent, _ = printer
    jid = _job(pid, sid)
    r = client.get(f"/api/printers/{pid}/firstlayer").json()
    assert r == {"job_id": jid, "on": False, "shot": None, "open": True}
    assert client.put(f"/api/jobs/{jid}/firstlayer", json={"on": True}).json() == {"job_id": jid, "on": True}
    assert client.get(f"/api/printers/{pid}/firstlayer").json()["on"] is True

    _layer(pid, a, 0, 1)            # still layer 1
    assert sent == []
    _layer(pid, a, 1, 2)
    assert len(sent) == 1
    n = sent[0]
    assert n["kind"] == "first_layer" and n["title"] == "U1: Erste Schicht fertig"
    assert n["url"] == f"#/printer/{pid}?firstlayer={jid}" and n["user_id"] == 1
    assert n["image"].startswith(f"/api/firstlayer/{jid}.jpg?exp=")

    _layer(pid, a, 2, 3)            # later layers: nothing more
    firstlayer._taken.clear()       # also not after a restart (note on disk)
    _layer(pid, a, 1, 2)
    assert len(sent) == 1

    r = client.get(f"/api/printers/{pid}/firstlayer").json()
    assert r["shot"]["job_id"] == jid and r["open"] is False
    img = client.get(r["shot"]["image_url"])
    assert img.status_code == 200 and img.content == b"\xff\xd8jpg"
    assert client.get(f"/api/firstlayer/{jid}.jpg?exp=9999999999&sig=x").status_code == 403
    assert client.get(f"/api/firstlayer/{jid}.jpg?exp=1&sig={firstlayer._sig(jid, 1)}").status_code == 403


def test_account_setting_and_option_wins(client, printer):
    pid, sid, a, sent, _ = printer
    assert client.put("/api/me/settings", json={"settings": {"first_layer": True}}).json()["settings"]["first_layer"]
    jid = _job(pid, sid, {"first_layer": False})   # switched off for this one print
    _layer(pid, a, 1, 2)
    assert sent == []
    conn = db.connect()
    conn.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (jid,))
    conn.commit()
    conn.close()
    a.state["job_file"] = "plate_8.gcode"
    _job(pid, sid, remote="plate_8.gcode")         # no option: the account setting counts
    _layer(pid, a, 1, 2)
    assert len(sent) == 1


def test_without_camera_and_late_layers(printer):
    pid, sid, a, sent, snaps = printer
    snaps["jpg"] = None
    _job(pid, sid, {"first_layer": True})
    _layer(pid, a, 0, 7)            # missed the change by far: too late to be useful
    assert sent == []
    _layer(pid, a, 0, 3)            # a little late (restart): still reported
    assert len(sent) == 1 and sent[0]["image"] is None


def test_not_while_paused_or_foreign_file(printer):
    pid, sid, a, sent, _ = printer
    _job(pid, sid, {"first_layer": True})
    _layer(pid, a, 1, 2, status="paused")
    assert sent == []
    a.state["job_file"] = "other.gcode"   # printed from the printer's screen
    _layer(pid, a, 1, 2)
    assert sent == []


def test_option_kept_by_job_creation():
    from app.printing import _clean_options
    assert _clean_options({"first_layer": 1, "x": True}) == {"first_layer": True}


def test_cleanup(client, tmp_path):
    firstlayer.keep(5, 1, b"jpg", now=1000)
    old = time.time() - (firstlayer.FRAME_DAYS + 1) * 86400
    import os
    for f in firstlayer.frames_dir().iterdir():
        os.utime(f, (old, old))
    firstlayer.keep(6, 1, None)
    assert firstlayer.cleanup() == 2
    assert firstlayer.taken(5) is None and firstlayer.taken(6)["image"] is False
