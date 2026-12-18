"""Filament lanes set by hand for Klipper printers with a filament changer Klipper doesn't report:
the setting (admin, Moonraker only, not the U1), the tool list and the 1:1 rule at the start."""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db
from app.printers.base import PrinterError
from app.printers.moonraker import MoonrakerAdapter

from .test_moonraker_ws import FakeMoonraker, _adapter, _fast_backoff, _until


def _printer(protocol="moonraker", model="voron", settings=None) -> int:
    conn = db.connect()
    try:
        return conn.execute(
            "INSERT INTO printers(name, model, protocol, host, settings) VALUES ('P', ?, ?, 'x', ?)",
            (model, protocol, json.dumps(settings or {})),
        ).lastrowid
    finally:
        conn.close()


def _settings(pid: int) -> dict:
    conn = db.connect()
    try:
        return json.loads(conn.execute("SELECT settings FROM printers WHERE id = ?", (pid,)).fetchone()[0] or "{}")
    finally:
        conn.close()


def _adapter_for(lanes=0, extruders=1, u1=False) -> MoonrakerAdapter:
    a = MoonrakerAdapter(
        {"id": 1, "host": "127.0.0.1", "model": "voron", "settings": {"lanes": lanes} if lanes else {}}, lambda *x: None
    )
    a._extruders = ["extruder"] + [f"extruder{i}" for i in range(1, extruders)]  # noqa: SLF001
    a._u1 = u1  # noqa: SLF001
    return a


def _tools(a: MoonrakerAdapter) -> list[dict]:
    status = {"print_stats": {"state": "standby"}, "webhooks": {"state": "ready"}}
    return asyncio.run(a._normalize(status))["tools"]  # noqa: SLF001


# --- setting ---------------------------------------------------------------------------------


def test_lanes_saved_and_zero_clears(client, admin):
    pid = _printer()
    r = client.patch(f"/api/printers/{pid}", json={"lanes": 4})
    assert r.status_code == 200, r.text
    assert _settings(pid)["lanes"] == 4
    client.patch(f"/api/printers/{pid}", json={"lanes": 0})
    assert "lanes" not in _settings(pid)


def test_lanes_limits(client, admin):
    pid = _printer()
    assert client.patch(f"/api/printers/{pid}", json={"lanes": -1}).status_code == 422
    assert client.patch(f"/api/printers/{pid}", json={"lanes": 17}).status_code == 422
    assert client.patch(f"/api/printers/{pid}", json={"lanes": 16}).status_code == 200


def test_lanes_only_for_moonraker_not_u1(client, admin):
    for pid in (_printer(protocol="bambu", model="bambu_p1s"), _printer(model="snapmaker_u1")):
        r = client.patch(f"/api/printers/{pid}", json={"lanes": 4})
        assert r.status_code == 400 and r.json()["detail"]["code"] == "not_supported"
        assert "lanes" not in _settings(pid)


def test_lanes_admin_only(client, admin):
    pid = _printer(settings={"lanes": 4})
    code = client.post("/api/admin/invites", json={"role": "user"}).json()["code"]
    user = TestClient(client.app, headers={"X-Plateful": "1"})
    assert (
        user.post("/api/auth/register", json={"username": "anna", "password": "geheim123", "code": code}).status_code
        == 200
    )
    r = user.patch(f"/api/printers/{pid}", json={"lanes": 2})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "admin_only"
    assert user.patch(f"/api/printers/{pid}", json={"lanes": 4}).status_code == 200  # unchanged: allowed
    assert _settings(pid)["lanes"] == 4


# --- tool list -------------------------------------------------------------------------------


@pytest.mark.parametrize("lanes,extruders,expected", [(0, 1, 1), (0, 2, 2), (4, 1, 4), (2, 3, 3), (16, 1, 16)])
def test_tool_list_is_max_of_extruders_and_lanes(lanes, extruders, expected):
    tools = _tools(_adapter_for(lanes, extruders))
    assert [t["index"] for t in tools] == list(range(expected))
    assert [t["label"] for t in tools] == [str(i + 1) for i in range(expected)]
    assert all(t["type"] is None and t["loaded"] is None for t in tools)


def test_u1_ignores_lanes():
    a = _adapter_for(lanes=8, u1=True)
    assert a._lanes() == 0  # noqa: SLF001
    a.check_mapping([3, 2, 1, 0])  # the U1 switches with MAP_TABLE


def test_lanes_change_reaches_the_websocket_state(monkeypatch):
    """The socket only sends changes: a new lane count shows at once, without waiting for an update."""
    _fast_backoff(monkeypatch)

    async def run():
        fake = FakeMoonraker()
        await fake.start()
        a, _ = await _adapter(fake)
        try:
            assert await _until(lambda: a.link == "ws" and len(a.state["tools"]) == 2)
            a.printer["settings"] = {"lanes": 5}
            await a.settings_changed()
            assert len(a.state["tools"]) == 5
            a.printer["settings"] = {}
            await a.settings_changed()
            assert len(a.state["tools"]) == 2
            assert fake.queries == 0
        finally:
            await a.stop()
            await fake.stop()

    asyncio.run(run())


# --- lane_order ------------------------------------------------------------------------------


def test_lane_order_needs_one_to_one():
    a = _adapter_for(lanes=4)
    a.check_mapping([0, 1, 2])
    a.check_mapping([0, -1, 2])  # unused filament
    with pytest.raises(PrinterError) as e:
        a.check_mapping([1, 0, 2])
    assert e.value.code == "lane_order" and e.value.extra["filaments"] == [1, 2]


def test_without_lanes_any_mapping():
    _adapter_for(lanes=0, extruders=2).check_mapping([1, 0])


def test_send_job_refuses_before_upload(tmp_path):
    a = _adapter_for(lanes=4)
    posts = []

    def http(req: httpx.Request) -> httpx.Response:
        posts.append(req.url.path)
        return httpx.Response(200, json={"result": "ok"})

    a.client = httpx.AsyncClient(transport=httpx.MockTransport(http), base_url="http://fake")
    f = tmp_path / "x.gcode"
    f.write_text("G28\n")
    with pytest.raises(PrinterError) as e:
        asyncio.run(a.send_job(f, "x.gcode", [2, 0], True, {}))
    assert e.value.code == "lane_order" and posts == []
    # only uploading: nothing is started, no rule
    asyncio.run(a.send_job(f, "x.gcode", [2, 0], False, {}))
    assert posts == ["/server/files/upload"]
    posts.clear()
    asyncio.run(a.send_job(f, "x.gcode", [0, 1], True, {}))
    assert posts == ["/server/files/upload", "/printer/print/start"]


def test_start_check_raises_lane_order(monkeypatch):
    """_ensure_can_start (print now, start a queued job) refuses before a job is created."""
    from fastapi import HTTPException

    from app import printing
    from app.printers.manager import manager

    a = _adapter_for(lanes=4)
    a.state["status"] = "idle"
    monkeypatch.setitem(manager.adapters, 1, a)
    monkeypatch.setattr(manager, "public", lambda pid: {"plate_clear": True})
    printing._ensure_can_start(1, [0, 1], False)  # noqa: SLF001
    with pytest.raises(HTTPException) as e:
        printing._ensure_can_start(1, [1, 0], False)  # noqa: SLF001
    assert e.value.status_code == 409 and e.value.detail["code"] == "lane_order"
    assert e.value.detail["filaments"] == [1, 2]
