import asyncio
import json

import httpx
import pytest

from app.engine import catalog
from app.printers import prusalink
from app.printers.base import PrinterError
from tests.test_machines import lib, needs_profiles  # noqa: F401

STATUS = {
    "printer": {
        "state": "PRINTING",
        "temp_nozzle": 214.6,
        "target_nozzle": 215,
        "temp_bed": 59.8,
        "target_bed": 60,
        "speed": 100,
    },
    "job": {"id": 7, "progress": 42, "time_remaining": 1800, "time_printing": 600},
    "storage": {"name": "usb", "path": "/usb/", "read_only": False},
}
JOB = {
    "id": 7,
    "state": "PRINTING",
    "progress": 42,
    "time_printing": 600,
    "file": {"name": "CUBE~1.GCO", "display_name": "cube.gcode", "path": "/usb/plateful"},
}


class FakePrinter:
    def __init__(self, status=STATUS):
        self.status = status
        self.calls = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append((req.method, req.url.path, dict(req.headers)))
        p = req.url.path
        if p == "/api/version":
            return httpx.Response(
                200,
                json={"api": "2.0.0", "printer": "MK4S", "version": "6.2", "text": "PrusaLink", "firmware": "6.2.0"},
            )
        if p == "/api/v1/info":
            return httpx.Response(200, json={"name": "Workshop MK4S", "nozzle_diameter": 0.6})
        if p == "/api/v1/storage":
            return httpx.Response(
                200,
                json={
                    "storage_list": [
                        {"type": "LOCAL", "path": "/local", "available": True, "read_only": True},
                        {"type": "USB", "path": "/usb", "available": True, "read_only": False},
                    ]
                },
            )
        if p == "/api/v1/status":
            return httpx.Response(200, json=self.status)
        if p == "/api/v1/job":
            return httpx.Response(200, json=JOB)
        if p.startswith("/api/v1/files/") and req.method == "PUT":
            req.read()
            return httpx.Response(201)
        if p.startswith("/api/v1/job/7"):
            return httpx.Response(204)
        return httpx.Response(404)


@pytest.fixture()
def fake(monkeypatch):
    printer = FakePrinter()

    def client(host, port, code, timeout=8):
        return httpx.AsyncClient(base_url="http://printer", transport=httpx.MockTransport(printer))

    monkeypatch.setattr(prusalink, "_client", client)
    return printer


def _adapter():
    return prusalink.PrusaLinkAdapter(
        {"id": 1, "host": "x", "model": "orca:Prusa MK4S 0.4 nozzle"}, lambda *a: asyncio.sleep(0)
    )


def test_status_and_job(fake):
    async def run():
        a = _adapter()
        a.client = prusalink._client("x", None, None)
        await a._discover()
        st = a._normalize(fake.status, JOB)
        await a.client.aclose()
        return a, st

    a, st = asyncio.run(run())
    assert a._storage == "usb"
    assert st["status"] == "printing" and st["progress"] == 0.42 and st["remaining"] == 1800
    assert st["temps"]["nozzle"][0] == {"cur": 215, "target": 215} and st["temps"]["bed"]["target"] == 60
    assert st["job_name"] == "cube.gcode" and st["nozzle"] == {"diameter": "0.6", "type": None}


@pytest.mark.parametrize(
    "raw,status",
    [
        ("IDLE", "idle"),
        ("READY", "idle"),
        ("FINISHED", "finished"),
        ("STOPPED", "idle"),
        ("ATTENTION", "paused"),
        ("ERROR", "error"),
        ("PAUSED", "paused"),
        ("BUSY", "preparing"),
    ],
)
def test_states(raw, status):
    a = _adapter()
    st = a._normalize({"printer": {"state": raw}}, None)
    assert st["status"] == status
    if raw == "ATTENTION":
        assert st["stage"] == "attention"


def test_upload_and_commands(fake, tmp_path):
    f = tmp_path / "cube.gcode"
    f.write_bytes(b"G28\n" * 1000)

    async def run():
        a = _adapter()
        a.client = prusalink._client("x", None, None)
        name = await a.send_job(f, "cube.gcode", [0], True, {})
        a._job_id = 7
        await a.command("pause")
        await a.command("cancel")
        await a.client.aclose()
        return name

    assert asyncio.run(run()) == "plateful/cube.gcode"
    put = next(c for c in fake.calls if c[0] == "PUT" and c[1].startswith("/api/v1/files/"))
    assert put[1] == "/api/v1/files/usb/plateful/cube.gcode"
    assert put[2]["print-after-upload"] == "?1" and put[2]["overwrite"] == "?1"
    assert put[2]["content-length"] == str(4000)
    assert ("PUT", "/api/v1/job/7/pause") in [(m, p) for m, p, _ in fake.calls]
    assert ("DELETE", "/api/v1/job/7") in [(m, p) for m, p, _ in fake.calls]


def test_probe(fake):
    found = asyncio.run(prusalink.probe("x", "secret"))
    assert found["model"] == "orca:Prusa MK4S 0.4 nozzle" and found["name"] == "Workshop MK4S"


def test_probe_wrong_password(monkeypatch):
    def client(host, port, code, timeout=8):
        return httpx.AsyncClient(
            base_url="http://printer",
            transport=httpx.MockTransport(
                lambda r: httpx.Response(401, headers={"www-authenticate": 'Digest realm="Printer API"'})
            ),
        )

    monkeypatch.setattr(prusalink, "_client", client)
    with pytest.raises(PrinterError) as e:
        asyncio.run(prusalink.probe("x", "wrong"))
    assert e.value.code == "access_denied"
    # without a password a bare digest challenge (e.g. a router) is no Prusa
    assert asyncio.run(prusalink.probe("x", None)) is None


def test_model_for():
    assert prusalink.model_for("COREONE") == "orca:Prusa CORE One 0.4 nozzle"
    assert prusalink.model_for("XL") == "orca:Prusa XL 0.4 nozzle"
    assert prusalink.model_for("Ender") is None


@needs_profiles
def test_prusa_models_use_prusalink(lib):  # noqa: F811
    for t in prusalink.TYPES.values():
        assert catalog.model(f"orca:{t} 0.4 nozzle")["protocol"] == "prusalink"
    assert catalog.model("orca:Voron 2.4 350 0.4 nozzle")["protocol"] == "moonraker"


@needs_profiles
def test_add_needs_password(client, admin, monkeypatch, lib):  # noqa: F811
    r = client.post("/api/printers", json={"name": "MK4S", "model": "orca:Prusa MK4S 0.4 nozzle", "host": "192.0.2.5"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "missing_password"
    assert json  # keep import


def test_migration_keeps_jobs(client, admin):
    from app import db
    from tests.test_library import _upload

    fid = _upload(client, "cube.stl")["id"]
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('P', 'bambu_p1s', 'bambu', 'x')"
        ).lastrowid
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, status) VALUES (?, 1, ?, 'bambu_p1s', 'done')",
            (fid, pid),
        ).lastrowid
        conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status) VALUES (?, ?, 1, 'j', 'done')", (sid, pid)
        )
        conn.execute("PRAGMA user_version = 8")
    finally:
        conn.close()
    db.migrate()
    conn = db.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM jobs WHERE printer_id = ?", (pid,)).fetchone()[0] == 1
        assert conn.execute("SELECT printer_id FROM slices WHERE id = ?", (sid,)).fetchone()[0] == pid
        conn.execute("INSERT INTO printers(name, model, protocol, host) VALUES ('M', 'm', 'prusalink', 'y')")
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()


def test_slicer_fixes_for_prusa_profiles():
    from app.engine import slicer

    m = {"name": "Prusa MK4S 0.4 nozzle", "printer_notes": ["Keep\nPRINTER_MODEL_MK4S"]}
    slicer._text_keys(m)  # noqa: SLF001
    assert m["printer_notes"] == "Keep\nPRINTER_MODEL_MK4S"
    proc = {"compatible_printers": [], "compatible_printers_condition": "printer_notes=~/.*MK4S.*/"}
    fil = {"compatible_printers": ["Prusa MK4S 0.4 nozzle"], "compatible_printers_condition": "x"}
    slicer._pin_compatible(m, [proc, fil])  # noqa: SLF001
    assert proc == {"compatible_printers": ["Prusa MK4S 0.4 nozzle"], "compatible_printers_condition": ""}
    assert fil["compatible_printers_condition"] == "x"  # already names the printer: untouched
