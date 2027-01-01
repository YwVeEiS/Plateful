"""Print again (/api/jobs/{id}/repeat): same G-code, other slots if the printer can take them."""

import json

import pytest

from app import config, db, printing
from app.printers.base import Adapter, empty_state
from app.printers.manager import manager

from .fakes import ProtocolCaps

TOOLS = [
    {"index": 0, "type": "PLA", "empty": False},
    {"index": 1, "type": "PLA", "empty": False},
    {"index": 2, "type": "PETG", "empty": False},
    {"index": 3, "type": None, "empty": True},
]


class FakePrinter(ProtocolCaps, Adapter):
    def __init__(self, row, protocol):
        super().__init__(row, self._noop)
        self.protocol = protocol
        self.state = {**empty_state(), "status": "idle", "tools": TOOLS}

    async def _noop(self, pid):
        return None

    def check_ready(self, mapping, autoload=False):
        return None


@pytest.fixture()
def job(client, admin, monkeypatch):
    sent = []

    async def fake_send(job_id, start):
        sent.append(job_id)

    monkeypatch.setattr(printing.jobs, "_send", fake_send)
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('P', 'bambu_p1s', 'bambu', 'x')"
        ).lastrowid
        fid = conn.execute(
            "INSERT INTO files(user_id, name, ext, size, sha256) VALUES (1, 'box.3mf', '.3mf', 1, 'x')"
        ).lastrowid
        result = {
            "output": "print.gcode.3mf",
            "filament_types": ["PLA", "PLA"],
            "filament_colours": ["#FF0000", "#00FF00"],
            "used_filaments": [1],
        }
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, status, result, params) "
            "VALUES (?, 1, ?, 'bambu_p1s', 'done', ?, ?)",
            (fid, pid, json.dumps(result), json.dumps({"mapping": [0, 0]})),
        ).lastrowid
        jid = conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, mapping, options, position) "
            "VALUES (?, ?, 1, 'box', 'done', '[-1, 0]', ?, 1)",
            (sid, pid, json.dumps({"bed_level": True, "skip": ["3"]})),
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    d = config.SLICES_DIR / str(sid)
    d.mkdir(parents=True)
    (d / "print.gcode.3mf").write_bytes(b"x")
    row = {"id": pid, "name": "P", "model": "bambu_p1s", "protocol": "bambu", "host": "x", "settings": {}}
    manager.rows[pid] = row
    manager.adapters[pid] = FakePrinter(row, "bambu")
    yield jid, pid, d, sent
    manager.adapters.clear()
    manager.rows.clear()


def test_info(client, job):
    jid, *_ = job
    r = client.get(f"/api/jobs/{jid}/repeat").json()
    assert r["filaments"] == [{"index": 1, "slot": 0, "type": "PLA", "color": "#00FF00"}]
    assert r["slice_ready"] and r["can_remap"] and r["file_id"]


def test_again_with_another_slot(client, job):
    jid, pid, d, sent = job
    r = client.post(f"/api/jobs/{jid}/repeat", json={"slots": {"1": 1}, "plate_confirmed": True})
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["mapping"] == [-1, 1] and new["slice_id"] and new["options"] == {"bed_level": True}
    assert sent == [new["id"]]


def test_needs_slice(client, job):
    jid, pid, d, sent = job
    r = client.post(f"/api/jobs/{jid}/repeat", json={"slots": {"1": 2}, "plate_confirmed": True})
    assert r.json()["detail"] == {"code": "needs_slice", "reason": "material"}  # PETG in slot 3
    assert client.post(f"/api/jobs/{jid}/repeat", json={"slots": {"1": 3}}).json()["detail"]["code"] == "slot_unknown"
    manager.adapters[pid].protocol = "moonraker"  # other Klipper printer: can't reassign
    r = client.post(f"/api/jobs/{jid}/repeat", json={"slots": {"1": 1}, "plate_confirmed": True})
    assert r.json()["detail"]["reason"] == "no_remap"
    assert client.post(f"/api/jobs/{jid}/repeat", json={"plate_confirmed": True}).status_code == 200  # same slots
    (d / "print.gcode.3mf").unlink()
    assert client.post(f"/api/jobs/{jid}/repeat", json={}).json()["detail"]["reason"] == "slice_gone"
    assert not client.get(f"/api/jobs/{jid}/repeat").json()["slice_ready"]
