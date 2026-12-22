"""Skipping objects before and during a print (engine/objects.py, /api/printers/{id}/objects, /api/jobs/{id}/skip)."""

import asyncio
import json

import pytest

from app import config, db, printing
from app.engine import objects
from app.printers.base import Adapter, empty_state
from app.printers.manager import manager

BAMBU = """; HEADER
G1 X0 Y0
; printing object Cube.stl id:1 copy 0
; start printing object, unique label id: 7
G1 X10 Y10
G1 X20 Y10 E1
G1 X20 Y20 E1
G1 X10 Y20 E1
; printing object Cube.stl id:1 copy 1
; stop printing object, unique label id: 7
; start printing object, unique label id: 9
G1 X50 Y50
G1 X60 Y50 E1
G1 X60 Y60 E1
; stop printing object, unique label id: 9
; CHANGE_LAYER
; start printing object, unique label id: 7
G1 X100 Y100 E1
; stop printing object, unique label id: 7
; CHANGE_LAYER
"""

KLIPPER = """EXCLUDE_OBJECT_DEFINE NAME=Cube.stl_id_0_copy_0 CENTER=15,15 POLYGON=[[10,10],[20,10],[20,20]]
EXCLUDE_OBJECT_DEFINE NAME=Cube.stl_id_0_copy_1 CENTER=55,55 POLYGON=[[50,50],[60,50],[60,60]]
EXCLUDE_OBJECT_START NAME=Cube.stl_id_0_copy_0
"""


def test_read_bambu_labels(tmp_path):
    p = tmp_path / "p.gcode"
    p.write_text(BAMBU)
    objs = objects.read(p)
    assert [(o["id"], o["name"]) for o in objs] == [("7", "Cube.stl"), ("9", "Cube.stl (2)")]
    # outline only from the first layer (not X100 from layer 2)
    assert sorted(map(tuple, objs[0]["polygon"])) == [(10, 10), (10, 20), (20, 10), (20, 20)]
    assert sorted(map(tuple, objs[1]["polygon"])) == [(50, 50), (60, 50), (60, 60)]


def test_read_klipper_labels(tmp_path):
    p = tmp_path / "p.gcode"
    p.write_text(KLIPPER)
    objs = objects.read(p)
    assert [(o["id"], o["name"]) for o in objs] == [
        ("Cube.stl_id_0_copy_0", "Cube.stl"),
        ("Cube.stl_id_0_copy_1", "Cube.stl (2)"),
    ]
    assert objs[1]["polygon"] == [[50, 50], [60, 50], [60, 60]]


class FakePrinter(Adapter):
    protocol = "bambu"

    def __init__(self, row):
        super().__init__(row, self._noop)
        self.sent = []
        self.state = {**empty_state(), "status": "idle"}

    async def _noop(self, pid):
        return None

    async def skip_objects(self, ids):
        self.sent.append(list(ids))
        self.state = {**self.state, "skipped_objects": [*self.state["skipped_objects"], *ids]}


@pytest.fixture()
def setup(client, admin):
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('P', 'bambu_p1s', 'bambu', 'x')"
        ).lastrowid
        fid = conn.execute(
            "INSERT INTO files(user_id, name, ext, size, sha256) VALUES (1, 'cubes.3mf', '.3mf', 1, 'x')"
        ).lastrowid
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, status, result, params) "
            "VALUES (?, 1, ?, 'bambu_p1s', 'done', ?, '{}')",
            (fid, pid, json.dumps({"output": "plate_1.gcode"})),
        ).lastrowid
        jid = conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, mapping, options, "
            "position) VALUES (?, ?, 1, 'cubes', 'queued', '[0]', '{}', 1)",
            (sid, pid),
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    d = config.SLICES_DIR / str(sid)
    d.mkdir(parents=True)
    (d / "plate_1.gcode").write_text(BAMBU)
    row = {"id": pid, "name": "P", "model": "bambu_p1s", "protocol": "bambu", "host": "x", "settings": {}}
    manager.rows[pid] = row
    manager.adapters[pid] = FakePrinter(row)
    yield pid, jid
    manager.adapters.clear()
    manager.rows.clear()


def test_choose_before_start(client, setup):
    pid, jid = setup
    r = client.get(f"/api/jobs/{jid}/objects")
    assert [o["id"] for o in r.json()["objects"]] == ["7", "9"] and r.json()["skipped"] == []
    r = client.put(f"/api/jobs/{jid}/skip", json={"ids": ["9"]})
    assert r.status_code == 200 and r.json()["options"]["skip"] == ["9"]
    assert client.put(f"/api/jobs/{jid}/skip", json={"ids": ["7", "9"]}).json()["detail"]["code"] == "skip_all"
    assert client.put(f"/api/jobs/{jid}/skip", json={"ids": ["5"]}).status_code == 400
    assert "skip" not in client.put(f"/api/jobs/{jid}/skip", json={"ids": []}).json()["options"]


def test_skip_while_printing(client, setup):
    pid, jid = setup
    conn = db.connect()
    conn.execute("UPDATE jobs SET status = 'printing', remote_file = 'cubes_5.gcode.3mf' WHERE id = ?", (jid,))
    conn.commit()
    conn.close()
    a = manager.adapters[pid]
    assert (
        client.post(f"/api/printers/{pid}/objects/skip", json={"ids": ["9"]}).json()["detail"]["code"]
        == "printer_not_printing"
    )
    a.state = {**a.state, "status": "printing", "job_file": "cubes_5.gcode.3mf"}
    r = client.get(f"/api/printers/{pid}/objects")
    assert [o["name"] for o in r.json()["objects"]] == ["Cube.stl", "Cube.stl (2)"] and r.json()["job_id"] == jid
    r = client.post(f"/api/printers/{pid}/objects/skip", json={"ids": ["9"]})
    assert r.status_code == 200 and a.sent == [["9"]]
    assert client.get(f"/api/printers/{pid}/objects").json()["skipped"] == ["9"]
    assert client.post(f"/api/printers/{pid}/objects/skip", json={"ids": ["7"]}).json()["detail"]["code"] == "skip_all"
    assert client.get("/api/jobs").json()["jobs"][0]["options"]["skip"] == ["9"]


def test_chosen_skips_are_sent_after_the_start(client, setup, monkeypatch):
    pid, jid = setup
    conn = db.connect()
    conn.execute(
        "UPDATE jobs SET status = 'printing', remote_file = 'cubes_5.gcode.3mf', options = ? WHERE id = ?",
        (json.dumps({"skip": ["9"]}), jid),
    )
    conn.commit()
    conn.close()
    a = manager.adapters[pid]
    a.state = {**a.state, "status": "preparing", "job_file": "cubes_5.gcode.3mf"}
    real_sleep = asyncio.sleep
    monkeypatch.setattr(printing.jobs.asyncio, "sleep", lambda s: real_sleep(0))
    asyncio.run(printing._apply_skip(jid))
    assert a.sent == [["9"]]


def test_finished_right_after_sending_is_not_done(client, setup):
    """Bambu reports the new file while still FINISH from the last print: the job isn't done yet."""
    pid, jid = setup
    conn = db.connect()
    conn.execute("UPDATE jobs SET status = 'printing', remote_file = 'cubes_5.gcode.3mf' WHERE id = ?", (jid,))
    conn.commit()
    conn.close()
    cur = {**empty_state(), "status": "finished", "job_file": "cubes_5.gcode.3mf"}
    asyncio.run(printing.on_printer_change(pid, {**cur, "job_file": "old_4.gcode.3mf"}, cur))
    assert client.get("/api/jobs").json()["jobs"][0]["status"] == "printing"
    asyncio.run(printing.on_printer_change(pid, {**cur, "status": "printing"}, cur))
    assert client.get("/api/jobs").json()["jobs"][0]["status"] == "done"
