"""Lean printer list for the Android widget (/api/printers/summary)."""

import json

import pytest

from app import config, db
from app.printers.base import Adapter, empty_state
from app.printers.manager import manager
from app.summary import pretty_name


class FakePrinter(Adapter):
    def __init__(self, row, **state):
        super().__init__(row, self._noop)
        self.protocol = row["protocol"]
        self.state = {**empty_state(), **state}

    async def _noop(self, pid):
        return None


def _printer(conn, name, protocol="moonraker"):
    pid = conn.execute(
        "INSERT INTO printers(name, model, protocol, host) VALUES (?, 'm', ?, 'x')", (name, protocol)
    ).lastrowid
    return pid, {"id": pid, "name": name, "model": "m", "protocol": protocol, "host": "x", "settings": {}}


@pytest.fixture()
def printers(client, admin):
    conn = db.connect()
    try:
        u1, u1_row = _printer(conn, "U1")
        p1s, p1s_row = _printer(conn, "P1S", "bambu")
        mk4, mk4_row = _printer(conn, "MK4", "prusalink")
        fid = conn.execute(
            "INSERT INTO files(user_id, name, ext, size, sha256) VALUES (1, 'clip.stl', '.stl', 1, 'x')"
        ).lastrowid
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, status, result, params) "
            "VALUES (?, 1, ?, 'm', 'done', ?, '{}')",
            (fid, u1, json.dumps({})),
        ).lastrowid
        conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, started_at) "
            "VALUES (?, ?, 1, 'Clip', 'printing', '2026-12-10 10:00:00')",
            (sid, u1),
        )
        conn.commit()
    finally:
        conn.close()
    d = config.SLICES_DIR / str(sid)
    d.mkdir(parents=True)
    (d / "thumb.png").write_bytes(b"\x89PNG")
    manager.rows.update({u1: u1_row, p1s: p1s_row, mk4: mk4_row})
    manager.adapters[u1] = FakePrinter(
        u1_row, status="printing", progress=0.4234, remaining=4800.4, job_file="Clip_Halter_3.gcode", job_name=None
    )
    manager.adapters[p1s] = FakePrinter(
        p1s_row, status="paused", progress=0.9, remaining=600, job_name="Deckel.gcode.3mf"
    )
    manager.adapters[mk4] = FakePrinter(mk4_row, status="idle", progress=None, remaining=None, job_file="alt.gcode")
    yield u1, p1s, mk4, sid
    manager.adapters.clear()
    manager.rows.clear()


def test_summary(client, printers):
    u1, p1s, mk4, sid = printers
    r = client.get("/api/printers/summary")
    assert r.status_code == 200, r.text
    body = r.json()
    by = {p["id"]: p for p in body["printers"]}
    assert body["busy"] == 2
    assert by[u1] == {
        "id": u1,
        "name": "U1",
        "status": "printing",
        "progress": 0.423,
        "remaining": 4800,
        "job_name": "Clip Halter",
        "thumb_url": f"/api/printers/{u1}/thumbnail.png?v={sid}",
    }
    # paused: progress yes, no preview (no Plateful job)
    assert by[p1s]["status"] == "paused" and by[p1s]["job_name"] == "Deckel" and by[p1s]["thumb_url"] is None
    # idle: neither old job name nor remaining time
    assert by[mk4] == {
        "id": mk4,
        "name": "MK4",
        "status": "idle",
        "progress": None,
        "remaining": None,
        "job_name": None,
        "thumb_url": None,
    }
    # only the fields the widget needs, much less than /api/printers
    assert set(by[u1]) == {"id", "name", "status", "progress", "remaining", "job_name", "thumb_url"}
    # the preview URL works
    assert client.get(by[u1]["thumb_url"]).status_code == 200


def test_summary_finished_and_odd_values(client, printers):
    u1, p1s, mk4, sid = printers
    manager.adapters[u1].state.update(status="finished", progress=1.2, remaining=0)
    manager.adapters[p1s].state.update(status="printing", progress="x", remaining=-5)
    by = {p["id"]: p for p in client.get("/api/printers/summary").json()["printers"]}
    # finished: the print still lies on the plate, so name and preview stay
    assert by[u1]["progress"] == 1.0 and by[u1]["remaining"] is None and by[u1]["thumb_url"]
    assert by[p1s]["progress"] is None and by[p1s]["remaining"] is None


def test_summary_empty_and_auth(client, admin):
    assert client.get("/api/printers/summary").json() == {"printers": [], "busy": 0}
    client.post("/api/auth/logout")
    assert client.get("/api/printers/summary").status_code == 401


@pytest.mark.parametrize(
    "raw, pretty",
    [
        ("Clip_Halter_3.gcode", "Clip Halter"),
        ("plate/Deckel.gcode.3mf", "Deckel"),
        ("Box.3MF", "Box"),
        (None, None),
        ("", None),
    ],
)
def test_pretty_name(raw, pretty):
    assert pretty_name(raw) == pretty
