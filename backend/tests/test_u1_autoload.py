"""U1: a tool the print needs has a spool in its feeder but no filament in the nozzle. Plateful loads it with the
printer's own routine (AUTO_FEEDING EXTRUDER=n LOAD=1) before it uploads and starts; a failed or timed-out load
starts nothing. Moonraker is mocked: nothing here talks to a printer."""

import asyncio
import json

import httpx
import pytest
from fastapi import HTTPException

from app import config, db, printing
from app.live import hub
from app.printers.base import PrinterError
from app.printers.manager import manager
from app.printers.moonraker import MoonrakerAdapter

STATES = ("load_finish", "load_finish", "preload_finish", "load_finish")


def _feed(states=STATES, detected=(True,) * 4, auto_off=(False,) * 4, error="ok"):
    return {
        f"extruder{i}": {
            "module_exist": True,
            "filament_detected": detected[i],
            "disable_auto": auto_off[i],
            "channel_state": states[i],
            "channel_error": error,
        }
        for i in range(4)
    }


def _status(**feed_args):
    f = _feed(**feed_args)
    return {
        "print_stats": {"state": "standby"},
        "webhooks": {"state": "ready"},
        "print_task_config": {
            "filament_type": ["PLA", "PLA", "PETG", "PLA"],
            "filament_color_rgba": ["FFFFFFFF", "000000FF", "FF0000FF", "00FF00FF"],
        },
        "filament_feed left": {"extruder0": f["extruder0"], "extruder1": f["extruder1"]},
        "filament_feed right": {"extruder2": f["extruder2"], "extruder3": f["extruder3"]},
    }


class Moonraker:
    """Answers the requests of a load and a start; after a load the feeder reports `after`."""

    def __init__(self, after="load_finish", gcode_status=200, timeout=False):
        self.calls: list[str] = []
        self.after = after
        self.gcode_status = gcode_status
        self.timeout = timeout
        self.loading_seen: list[int | None] = []
        self.adapter: MoonrakerAdapter | None = None

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path == "/printer/gcode/script":
            script = req.url.params["script"]
            self.calls.append(script)
            if script.startswith("AUTO_FEEDING"):
                self.loading_seen.append(self.adapter.loading if self.adapter else None)
                if self.timeout:
                    raise httpx.ReadTimeout("no answer", request=req)
                if self.gcode_status >= 300:
                    return httpx.Response(self.gcode_status, json={"error": {"message": "extruder[2]: load fail"}})
            return httpx.Response(200, json={"result": "ok"})
        if path == "/printer/objects/query":
            self.calls.append("query feed")
            states = tuple(self.after if i == 2 else s for i, s in enumerate(STATES))
            return httpx.Response(200, json={"result": {"status": _status(states=states)}})
        self.calls.append(path)
        return httpx.Response(200, json={"result": "ok"})


def _u1(http: Moonraker | None = None, **status) -> MoonrakerAdapter:
    a = MoonrakerAdapter({"id": 1, "host": "127.0.0.1", "model": "snapmaker_u1", "settings": {}}, _noop)
    a._u1 = True  # noqa: SLF001
    a._extruders = ["extruder", "extruder1", "extruder2", "extruder3"]  # noqa: SLF001
    a._objects = ["print_task_config", "gcode_macro AUTO_FEEDING"]  # noqa: SLF001
    a.state = asyncio.run(a._normalize(_status(**status)))  # noqa: SLF001
    if http:
        http.adapter = a
        a.client = httpx.AsyncClient(transport=httpx.MockTransport(http), base_url="http://fake")
    return a


async def _noop(*args):
    return None


# --- adapter -------------------------------------------------------------------------------------------------


def test_state_reports_the_tool_as_not_loaded_but_detected():
    t = _u1().state["tools"][2]
    assert t["loaded"] is False and t["detected"] is True and not t["empty"]


def test_check_ready_lets_a_loadable_tool_pass_only_with_autoload():
    a = _u1()
    with pytest.raises(PrinterError) as e:
        a.check_ready([0, 2])
    assert e.value.code == "tool_not_loaded" and e.value.extra["tools"] == [3]
    a.check_ready([0, 2], autoload=True)
    assert a.loadable([0, 2, 2, -1]) == [2]  # each tool once, unused filaments left out
    assert a.loadable([0, 1]) == []


def test_no_spool_in_the_feeder_is_still_refused():
    a = _u1(detected=(True, True, False, True))
    assert a.loadable([2]) == []
    with pytest.raises(PrinterError) as e:
        a.check_ready([2], autoload=True)
    assert e.value.code == "tool_no_filament" and e.value.extra["tools"] == [3]


def test_auto_feeding_switched_off_is_refused():
    a = _u1(auto_off=(False, False, True, False))
    with pytest.raises(PrinterError) as e:
        a.check_ready([2], autoload=True)
    assert e.value.code == "tool_autoload_off"


def test_no_autoload_without_the_macro_or_on_other_klipper_printers():
    a = _u1()
    a._objects = ["print_task_config"]  # noqa: SLF001
    assert a.loadable([2]) == []
    assert a.capabilities()["filament_autoload"] is True
    other = MoonrakerAdapter({"id": 2, "host": "x", "model": "voron"}, _noop)
    assert other.loadable([0]) == [] and other.capabilities()["filament_autoload"] is False


def test_load_tool_runs_the_printers_load_and_checks_the_feeder():
    http = Moonraker()
    a = _u1(http)
    asyncio.run(a.load_tool(2))
    assert http.calls == ["AUTO_FEEDING EXTRUDER=2 LOAD=1", "query feed"]
    assert http.loading_seen == [2] and a.loading is None


def test_load_answered_but_not_loaded_fails():
    """FEED_AUTO returns without an error when the feeder won't load: the channel state decides."""
    http = Moonraker(after="preload_finish")
    a = _u1(http)
    with pytest.raises(PrinterError) as e:
        asyncio.run(a.load_tool(2))
    assert e.value.code == "load_failed" and e.value.extra["tool"] == "3" and a.loading is None


def test_load_refused_by_the_printer_fails():
    http = Moonraker(gcode_status=400)
    a = _u1(http)
    with pytest.raises(PrinterError) as e:
        asyncio.run(a.load_tool(2))
    assert e.value.code == "load_failed" and "load fail" in e.value.detail and a.loading is None


def test_load_timeout():
    http = Moonraker(timeout=True)
    a = _u1(http)
    with pytest.raises(PrinterError) as e:
        asyncio.run(a.load_tool(2))
    assert e.value.code == "load_timeout" and e.value.extra["tool"] == "3"
    # Klipper may still be loading: the printer stays busy until its feeder reports the load as over
    assert a.loading == 2
    with pytest.raises(PrinterError) as e:
        a.check_ready([0], autoload=True)
    assert e.value.code == "printer_busy"
    asyncio.run(a._normalize(_status(states=("load_finish", "load_finish", "load_feeding", "load_finish"))))  # noqa: SLF001
    assert a.loading == 2
    asyncio.run(a._normalize(_status(states=("load_finish",) * 4)))  # noqa: SLF001
    assert a.loading is None


def test_printer_is_busy_while_loading():
    a = _u1()
    a.loading = 2
    for check in (lambda: a.ensure_idle(), lambda: a.check_ready([0], autoload=True)):
        with pytest.raises(PrinterError) as e:
            check()
        assert e.value.code == "printer_busy"


# --- job ------------------------------------------------------------------------------------------------------


@pytest.fixture()
def u1_job(client, admin, monkeypatch):
    """A finished slice for the U1 and a job in "sending", with a mocked Moonraker behind the adapter."""
    events: list[dict] = []

    async def broadcast(msg):
        if msg.get("type") == "job":
            events.append(msg["job"])

    monkeypatch.setattr(hub, "broadcast", broadcast)
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('U1', 'snapmaker_u1', 'moonraker', 'x')"
        ).lastrowid
        fid = conn.execute(
            "INSERT INTO files(user_id, name, ext, size, sha256) VALUES (1, 'frog.stl', '.stl', 1, 'x')"
        ).lastrowid
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, status, result, params) "
            "VALUES (?, 1, ?, 'snapmaker_u1', 'done', ?, ?)",
            (fid, pid, json.dumps({"output": "print.gcode", "used_filaments": [0, 1, 2]}), '{"mapping": [0, 2, 2]}'),
        ).lastrowid
        jid = conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, mapping, options, position) "
            "VALUES (?, ?, 1, 'frog', 'sending', '[0, 2, 2]', '{}', 1)",
            (sid, pid),
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    d = config.SLICES_DIR / str(sid)
    d.mkdir(parents=True)
    (d / "print.gcode").write_text("G28\n")
    yield {"pid": pid, "sid": sid, "jid": jid, "events": events}
    manager.adapters.clear()
    manager.rows.clear()


def _adapter_for_job(pid: int, http: Moonraker) -> MoonrakerAdapter:
    a = _u1(http)
    a.printer["id"] = pid
    manager.adapters[pid] = a
    return a


def _job(jid: int) -> dict:
    conn = db.connect()
    try:
        r = db.row(conn.execute("SELECT * FROM jobs WHERE id = ?", (jid,)))
    finally:
        conn.close()
    return printing.jobs.public_job(r)


def test_job_loads_first_then_uploads_and_starts(u1_job):
    http = Moonraker()
    _adapter_for_job(u1_job["pid"], http)
    asyncio.run(printing.jobs._send(u1_job["jid"], True))  # noqa: SLF001
    assert http.calls[:2] == ["AUTO_FEEDING EXTRUDER=2 LOAD=1", "query feed"]  # tool 3 once for two filaments
    assert http.calls[2] == "/server/files/upload"
    assert (
        http.calls[3].startswith("SDCARD_PRINT_FILE_WITH_PARAMETERS")
        and "MAP_TABLE=[[0,0],[1,2],[2,2]]" in (http.calls[3])
    )
    j = _job(u1_job["jid"])
    assert j["status"] == "printing" and j["loading"] is None
    loading = [e["loading"] for e in u1_job["events"] if e["loading"]]
    assert loading == [{"tool": 2, "label": "3", "n": 1, "of": 1}]
    assert printing.jobs._loading == {}  # noqa: SLF001


@pytest.mark.parametrize(
    "http,code", [(Moonraker(after="preload_finish"), "load_failed"), (Moonraker(timeout=True), "load_timeout")]
)
def test_failed_load_starts_nothing(u1_job, http, code):
    a = _adapter_for_job(u1_job["pid"], http)
    asyncio.run(printing.jobs._send(u1_job["jid"], True))  # noqa: SLF001
    assert "/server/files/upload" not in http.calls
    assert not any(c.startswith("SDCARD_PRINT") for c in http.calls)
    j = _job(u1_job["jid"])
    assert j["status"] == "failed" and j["error"]["code"] == code and j["error"]["tool"] == "3"
    assert printing.jobs._loading == {}  # noqa: SLF001
    assert a.loading == (2 if code == "load_timeout" else None)  # after a timeout busy until the feeder says so


def test_loaded_tools_send_no_load(u1_job):
    http = Moonraker()
    a = _adapter_for_job(u1_job["pid"], http)
    a.state = asyncio.run(a._normalize(_status(states=("load_finish",) * 4)))  # noqa: SLF001
    asyncio.run(printing.jobs._send(u1_job["jid"], True))  # noqa: SLF001
    assert not any(c.startswith("AUTO_FEEDING") for c in http.calls)
    assert _job(u1_job["jid"])["status"] == "printing"


def test_upload_only_loads_nothing(u1_job):
    http = Moonraker()
    _adapter_for_job(u1_job["pid"], http)
    asyncio.run(printing.jobs._send(u1_job["jid"], False))  # noqa: SLF001
    assert http.calls == ["/server/files/upload"]


def test_print_answer_names_the_tools_to_load(client, u1_job, monkeypatch):
    started = []

    async def fake_send(job_id, start):
        started.append(job_id)

    monkeypatch.setattr(printing.jobs, "_send", fake_send)
    a = _adapter_for_job(u1_job["pid"], Moonraker())
    a.state["status"] = "idle"
    r = client.post("/api/jobs", json={"slice_id": u1_job["sid"], "action": "print", "plate_confirmed": True})
    assert r.status_code == 200, r.text
    assert r.json()["autoload"] == ["3"] and r.json()["status"] == "sending"


def test_second_start_while_loading_is_busy(u1_job, monkeypatch):
    a = _adapter_for_job(u1_job["pid"], Moonraker())
    monkeypatch.setattr(manager, "public", lambda pid: {"plate_clear": True})
    monkeypatch.setitem(printing.jobs._loading, 99, {"printer_id": u1_job["pid"], "tool": 2})  # noqa: SLF001
    with pytest.raises(HTTPException) as e:
        printing.jobs._ensure_can_start(u1_job["pid"], [0], False)  # noqa: SLF001
    assert e.value.detail["code"] == "printer_busy"
    assert a.loading is None


def test_two_unloaded_tools_are_loaded_one_after_another(u1_job):
    http = Moonraker()
    a = _adapter_for_job(u1_job["pid"], http)
    states = ("preload_finish", "load_finish", "preload_finish", "load_finish")
    a.state = asyncio.run(a._normalize(_status(states=states)))  # noqa: SLF001
    loaded: list[int] = []

    async def load_tool(tool):
        loaded.append(tool)

    a.load_tool = load_tool  # type: ignore[method-assign]
    asyncio.run(printing.jobs._send(u1_job["jid"], True))  # noqa: SLF001
    assert loaded == [0, 2]
    steps = [e["loading"] for e in u1_job["events"] if e["loading"]]
    assert steps == [{"tool": 0, "label": "1", "n": 1, "of": 2}, {"tool": 2, "label": "3", "n": 2, "of": 2}]


def test_jobs_left_sending_by_a_restart_are_failed(u1_job):
    asyncio.run(printing.jobs.fail_interrupted())
    j = _job(u1_job["jid"])
    assert j["status"] == "failed" and j["error"]["code"] == "interrupted" and j["finished_at"]
    assert any(e["id"] == u1_job["jid"] and e["status"] == "failed" for e in u1_job["events"])


def test_refused_chained_start_keeps_the_tools_for_the_message(u1_job, monkeypatch):
    """Print in one step: a start refused with tool_no_filament keeps the tools, the dialog names them."""
    from app import push
    from app.printing import slices

    async def notify(*args, **kwargs):
        return 0

    monkeypatch.setattr(push, "notify", notify)

    a = _adapter_for_job(u1_job["pid"], Moonraker())
    a.state = asyncio.run(a._normalize(_status(detected=(True, True, False, True))))  # noqa: SLF001
    manager.rows[u1_job["pid"]] = {**a.printer, "name": "U1", "protocol": "moonraker", "settings": {}}
    conn = db.connect()
    try:
        params = {"mapping": [0, 2, 2], "then": {"state": "waiting", "action": "print", "plate_confirmed": True}}
        conn.execute("UPDATE slices SET params = ? WHERE id = ?", (json.dumps(params), u1_job["sid"]))
    finally:
        conn.close()
    asyncio.run(slices.run_then(u1_job["sid"]))
    conn = db.connect()
    try:
        then = json.loads(db.row(conn.execute("SELECT params FROM slices WHERE id = ?", (u1_job["sid"],)))["params"])[
            "then"
        ]
    finally:
        conn.close()
    assert then["state"] == "held" and then["reason"] == "tool_no_filament"
    assert then["reason_data"] == {"tools": [3]}
