"""Anycubic LAN Mode against a rebuilt printer: discovery document, signed sign-in, MQTT reports (fixtures), upload
and the start with the ACE mapping. No real printer is involved."""

import asyncio
import base64
import json
import os
from pathlib import Path

import httpx
import pytest

from app.engine import catalog, machines
from app.printers import aes, anycubic
from app.printers.base import PrinterError
from tests.test_machines import lib, needs_profiles  # noqa: F401

REPORTS = json.loads((Path(__file__).parent / "fixtures" / "anycubic_reports.json").read_text())
TOKEN = "0123456789abcdeffedcba9876543210"
TOPIC = "anycubic/anycubicCloud/v1/printer/public/20029/dev1/{}/report"


class FakePrinter:
    """Answers /info, /ctrl and the upload like a Kobra S1 Max in LAN Mode."""

    def __init__(self, ctrl_type="lan", upload_code=200):
        self.ctrl_type, self.upload_code = ctrl_type, upload_code
        self.calls = []
        self.uploaded = None

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append((req.method, req.url.host, req.url.path, dict(req.url.params)))
        if req.url.path == "/info":
            # the printer names another host in its URLs: Plateful must stay on the one it was given
            return httpx.Response(
                200,
                text=json.dumps(
                    {
                        "ctrlType": self.ctrl_type,
                        "token": TOKEN,
                        "ctrlInfoUrl": "http://198.51.100.7:18910/ctrl",
                        "modelId": "20029",
                        "cn": "SERIAL1",
                        "modelName": "Anycubic Kobra S1 Max",
                        "deviceType": "fdm",
                        "fileUploadurl": "http://198.51.100.7:18910/gcode_upload?s=SECRET",
                    }
                ),
            )
        if req.url.path == "/ctrl" and req.method == "POST":
            p = req.url.params
            if p["sign"] != anycubic.sign(TOKEN, int(p["ts"]), p["nonce"]) or len(p["did"]) != 32:
                return httpx.Response(200, json={"code": 401, "message": "sign error"})
            iv = "iv-source-1234567890"
            login = json.dumps(
                {"broker": "mqtts://198.51.100.7:9883", "username": "u", "password": "pw", "deviceId": "dev1"}
            ).encode()
            sealed = aes.encrypt_cbc(login, TOKEN[16:].encode(), iv.encode()[:16])
            return httpx.Response(
                200, json={"code": 200, "data": {"info": base64.b64encode(sealed).decode(), "token": iv}}
            )
        if req.url.path == "/gcode_upload" and req.method == "POST":
            body = req.read()
            self.uploaded = (req.headers.get("x-file-length"), req.url.params.get("s"), body)
            return httpx.Response(200, json={"code": self.upload_code, "data": {"gcode": "cube_12.gcode"}})
        return httpx.Response(404)


@pytest.fixture()
def fake(monkeypatch):
    printer = FakePrinter()

    def http(timeout=8):
        return httpx.AsyncClient(transport=httpx.MockTransport(printer))

    monkeypatch.setattr(anycubic, "_http", http)
    return printer


class FakeMqtt:
    def __init__(self):
        self.sent = []
        self.on_publish = None

    def publish(self, topic, payload):
        msg = json.loads(payload)
        self.sent.append((topic, msg))
        if self.on_publish:
            self.on_publish(topic, msg)

        class Info:
            rc = 0

        return Info()


def _adapter(host="192.0.2.10"):
    a = anycubic.AnycubicAdapter(
        {"id": 1, "host": host, "model": "orca:Anycubic Kobra S1 0.4 nozzle"}, lambda *x: asyncio.sleep(0)
    )
    a.login = {"model_id": "20029", "device_id": "dev1", "host": host, "port": 9883}
    a.connected = True
    a.client = FakeMqtt()
    return a


def _feed(a, *names):
    for n in names:
        msg = REPORTS[n]
        a.apply(TOPIC.format(msg["type"] or "info"), json.dumps(msg).encode())
    return a.normalize()


def test_aes_matches_fips197():
    key = bytes(range(16))
    assert (
        aes._encrypt_block(bytes.fromhex("00112233445566778899aabbccddeeff"), aes._expand(key)).hex()
        == "69c4e0d86a7b0430d8cdb78070b4c55a"
    )
    data, iv = os.urandom(70), os.urandom(16)
    assert aes.decrypt_cbc(aes.encrypt_cbc(data, key, iv), key, iv) == data
    # A wrong key gives random padding, which is valid about once in 256 tries with random data.
    # Fixed input whose wrong-key decryption is known to have bad padding keeps this deterministic.
    fixed, zero_iv = bytes(range(70)), bytes(16)
    with pytest.raises(ValueError):
        aes.decrypt_cbc(aes.encrypt_cbc(fixed, key, zero_iv), bytes(16), zero_iv)


def test_handshake_stays_on_the_given_host(fake):
    login = asyncio.run(anycubic.handshake("192.0.2.10"))
    assert login == {
        "host": "192.0.2.10",
        "port": 9883,
        "username": "u",
        "password": "pw",
        "device_id": "dev1",
        "model_id": "20029",
        "serial": "SERIAL1",
        "name": "Anycubic Kobra S1 Max",
    }
    assert {c[1] for c in fake.calls} == {"192.0.2.10"}


def test_handshake_lan_mode_off(fake):
    fake.ctrl_type = "cloud"
    with pytest.raises(PrinterError) as e:
        asyncio.run(anycubic.handshake("192.0.2.10"))
    assert e.value.code == "lan_mode_off"
    assert asyncio.run(anycubic.probe("192.0.2.10"))["lan_mode"] is False


def test_probe(fake):
    found = asyncio.run(anycubic.probe("192.0.2.10"))
    assert found["protocol"] == "anycubic" and found["name"] == "Anycubic Kobra S1 Max"
    assert found["model"] == "orca:Anycubic Kobra S1 Max 0.4 nozzle" and found["serial"] == "SERIAL1"
    assert anycubic.model_for(20025) == "orca:Anycubic Kobra S1 0.4 nozzle"
    assert anycubic.model_for("20029") == "orca:Anycubic Kobra S1 Max 0.4 nozzle"


def test_idle_state_and_temps():
    a = _adapter()
    st = _feed(a, "info_idle", "tempature", "light_query", "peripherie")
    assert st["status"] == "idle" and st["progress"] is None
    assert st["temps"]["nozzle"] == [{"cur": 221, "target": 220}] and st["temps"]["bed"] == {"cur": 59, "target": 60}
    assert st["temps"]["chamber"]["cur"] == 34  # S1 Max is enclosed
    assert st["light"] is True and st["speed"] == 2
    cam = a.camera()
    assert cam["kind"] == "flv" and cam["url"] == "http://192.0.2.10:18088/flv"  # host kept, not the reported one
    # a light command's answer is the bare object; a refused one is not believed
    assert _feed(a, "light_control_off")["light"] is False
    assert _feed(a, "light_control_refused")["light"] is False


def test_printing_paused_finished():
    a = _adapter()
    st = _feed(a, "info_printing")
    assert st["status"] == "printing" and st["progress"] == 0.6 and st["remaining"] == 42 * 60
    assert (st["layer"], st["layers"]) == (3, 5) and st["job_file"] == "cube_12.gcode" and st["job_name"] == "cube_12"
    assert st["fans"] == {"part": 0.55, "aux": 0.3}
    st = _feed(a, "print_progress")
    assert st["progress"] == 0.64 and st["remaining"] == 30 * 60
    st = _feed(a, "print_paused_stuck", "info_paused")
    assert st["status"] == "paused" and st["error"] == "Filament is stuck"
    st = _feed(a, "info_preheating")
    assert st["status"] == "preparing" and st["stage"] == "leveling" and st["job_file"] == "cube_12.gcode"
    st = _feed(a, "info_finished")
    assert st["status"] == "finished" and st["progress"] == 1.0 and st["remaining"] is None
    a.connected = False
    assert a.normalize()["status"] == "offline"


def test_ace_slots_two_units():
    a = _adapter()
    st = _feed(a, "info_idle", "ace_two_boxes", "extfilbox")
    tools = {t["index"]: t for t in st["tools"]}
    assert sorted(tools) == [0, 1, 2, 3, 4, 254]  # second ACE counts on from 4, the spool holder is 254
    assert tools[0] == {
        **tools[0],
        "label": "A1",
        "type": "PLA",
        "color": "#FFFFFF",
        "vendor": "Anycubic",
        "remain": 100,
        "unit": "ACE 2",
        "humidity": 24,
    }
    assert tools[1]["loaded"] is True and tools[1]["vendor"] is None
    assert tools[2]["empty"] is True and tools[2]["color"] is None
    assert tools[4]["label"] == "B1" and tools[4]["unit"] == "ACE Pro"
    assert tools[254]["type"] == "PLA" and tools[254]["color"] == "#FFC800"
    assert st["active_tool"] == 1
    st = _feed(a, "ace_slot_update")  # partial update: merged, nothing lost
    tools = {t["index"]: t for t in st["tools"]}
    assert tools[3]["remain"] == 75 and tools[3]["type"] == "PLA" and st["active_tool"] == 3


def test_no_ace_gives_the_spool_holder():
    a = _adapter()
    st = _feed(a, "info_idle", "empty_type")
    assert [t["index"] for t in st["tools"]] == [254]


def test_ams_settings():
    a = _adapter()
    tools = _feed(a, "ace_two_boxes")["tools"]
    s = anycubic.ams_settings([1, -1, 3], tools, ["#FF0000", "#00FF00", "#0000FF"], ["PETG", "PLA", "PLA"])
    assert s == {
        "use_ams": True,
        "ams_box_mapping": [
            {
                "paint_index": 0,
                "ams_index": 1,
                "paint_color": [255, 0, 0],
                "ams_color": [26, 26, 26],
                "material_type": "PETG",
            },
            {
                "paint_index": 2,
                "ams_index": 3,
                "paint_color": [0, 0, 255],
                "ams_color": [230, 30, 40],
                "material_type": "PLA",
            },
        ],
    }
    assert anycubic.ams_settings([254], tools, [], []) == {"use_ams": False, "ams_box_mapping": []}
    with pytest.raises(PrinterError):
        a.check_mapping([0, 254])


def test_gcode_filaments(tmp_path):
    f = tmp_path / "a.gcode"
    f.write_text(
        "; generated\nG28\n" + "G1 X1\n" * 1000 + "; filament_colour = #FF0000;#00FF00\n; filament_type = PLA;PETG\n"
    )
    assert anycubic.gcode_filaments(f) == (["#FF0000", "#00FF00"], ["PLA", "PETG"])


def _reply(a, code, state):
    msg = {"type": "print", "action": "start", "state": state, "code": code, "msg": "", "data": {"taskid": "-1"}}
    asyncio.get_running_loop().call_soon(a.apply, TOPIC.format("print"), json.dumps(msg).encode())


def test_upload_and_start_short_form(fake, tmp_path):
    f = tmp_path / "cube.gcode"
    f.write_text("G28\n; filament_colour = #1A1A1A\n; filament_type = PETG\n")

    async def run():
        a = _adapter()
        _feed(a, "info_idle", "ace_two_boxes")
        a.state = a.normalize()
        a.client.on_publish = lambda topic, m: m["action"] == "start" and _reply(a, 200, "preheating")
        return a, await a.send_job(f, "cube ü/12.gcode", [1], True, {})

    a, name = asyncio.run(run())
    assert name == "cube_12.gcode"  # as the printer kept it
    length, token, body = fake.uploaded
    assert length == str(f.stat().st_size) and token == "SECRET" and b'name="gcode"' in body
    assert b'name="filename"\r\n\r\ncube __12.gcode' in body
    starts = [m for t, m in a.client.sent if m["action"] == "start"]
    assert len(starts) == 1
    topic = next(t for t, m in a.client.sent if m["action"] == "start")
    assert topic == "anycubic/anycubicCloud/v1/web/printer/20029/dev1/print"
    d = starts[0]["data"]
    assert d["filetype"] == 1 and d["filepath"] == "/" and d["project_type"] == 1 and "md5" not in d
    assert d["ams_settings"]["ams_box_mapping"][0]["ams_index"] == 1
    assert d["ams_settings"]["ams_box_mapping"][0]["material_type"] == "PETG"


def test_start_falls_back_to_long_form_only_when_invalid(fake, tmp_path):
    f = tmp_path / "cube.gcode"
    f.write_text("G28\n")

    async def run(codes):
        a = _adapter()
        _feed(a, "info_idle")
        a.state = a.normalize()
        answers = iter(codes)
        a.client.on_publish = lambda topic, m: m["action"] == "start" and _reply(a, *next(answers))
        try:
            await a.start_print("cube.gcode", f, {"use_ams": False, "ams_box_mapping": []}, {})
            err = None
        except PrinterError as e:
            err = e.code
        return [m["data"] for t, m in a.client.sent if m["action"] == "start"], err

    sent, err = asyncio.run(run([(10110, "failed"), (200, "preheating")]))
    assert err is None and len(sent) == 2 and "md5" not in sent[0] and sent[1]["md5"] and sent[1]["filesize"] == 4
    sent, err = asyncio.run(run([(10101, "failed")]))
    assert err == "printer_busy" and len(sent) == 1  # never a second start on a busy printer
    sent, err = asyncio.run(run([(10115, "failed")]))
    assert err == "printer_refused" and len(sent) == 1


def test_upload_refused(fake, tmp_path):
    fake.upload_code = 19010
    f = tmp_path / "cube.gcode"
    f.write_text("G28\n")
    with pytest.raises(PrinterError) as e:
        asyncio.run(_adapter().upload(f, "cube.gcode"))
    assert e.value.code == "upload_failed" and "space" in e.value.detail


def test_commands_and_controls():
    async def run():
        a = _adapter()
        a.state = _feed(a, "info_printing")
        await a.command("pause")
        await a.command("cancel")
        await a.control("light", {"on": True})
        await a.control("fan", {"name": "part", "speed": 0.5})
        await a.control("speed", {"level": 4})
        await a.control("temp", {"heater": "bed", "target": 65})
        a.state = _feed(a, "info_finished")
        await a.control("temp", {"heater": "nozzle", "target": 200})
        with pytest.raises(PrinterError):
            await a.control("fan", {"name": "part", "speed": 1})
        return [
            (m["type"], m["action"], m["data"]) for t, m in a.client.sent if m["action"] not in ("query", "getInfo")
        ]

    sent = asyncio.run(run())
    assert sent == [
        ("print", "pause", {"taskid": "-1"}),
        ("print", "stop", {"taskid": "-1"}),
        ("light", "control", {"type": 2, "status": 1, "brightness": 100}),
        ("print", "update", {"taskid": "-1", "settings": {"fan_speed_pct": 50}}),
        ("print", "update", {"taskid": "-1", "settings": {"print_speed_mode": 3}}),
        ("print", "update", {"taskid": "-1", "settings": {"target_hotbed_temp": 65}}),
        ("tempature", "set", {"type": 0, "target_hotbed_temp": 0, "target_nozzle_temp": 200}),
    ]


def test_ace_is_asked_with_getinfo():
    a = _adapter()
    a.poll()
    sent = {m["type"]: m["action"] for t, m in a.client.sent}
    assert sent["multiColorBox"] == "getInfo" and sent["tempature"] == "query" and sent["info"] == "query"


def test_protocol_for():
    assert machines.protocol_for("Anycubic", "Anycubic Kobra S1 0.4 nozzle") == "anycubic"
    assert machines.protocol_for("Anycubic", "Anycubic Kobra 2 Neo 0.4 nozzle") == "moonraker"
    assert (
        machines._model_protocol(
            "Custom", "fdm_machine_common", {"printer_model": "Anycubic Kobra S1 Max"}, "My S1 Max"
        )
        == "anycubic"
    )
    assert machines.protocols_for("anycubic") == ("anycubic", "moonraker")
    assert machines.protocols_for("bambu") == ("bambu",)


@needs_profiles
def test_kobra_s1_uses_anycubic(lib):  # noqa: F811
    assert catalog.model("orca:Anycubic Kobra S1 0.4 nozzle")["protocol"] == "anycubic"


@needs_profiles
def test_add_printer(client, admin, fake, lib, monkeypatch):  # noqa: F811
    async def start(self):
        return None  # no broker connection in the test

    monkeypatch.setattr(anycubic.AnycubicAdapter, "start", start)
    body = {"name": "S1", "model": "orca:Anycubic Kobra S1 0.4 nozzle", "host": "192.0.2.10"}
    r = client.post("/api/printers", json={**body, "protocol": "bambu"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "model_protocol"
    fake.ctrl_type = "cloud"
    r = client.post("/api/printers", json=body)
    assert r.status_code == 400 and r.json()["detail"]["code"] == "lan_mode_off"
    fake.ctrl_type = "lan"
    r = client.post("/api/printers", json=body)
    assert r.status_code == 200 and r.json()["protocol"] == "anycubic"


def test_migration_allows_anycubic(client, admin):
    from app import db

    conn = db.connect()
    try:
        conn.execute("INSERT INTO printers(name, model, protocol, host) VALUES ('A', 'm', 'anycubic', 'y')")
    finally:
        conn.close()


def _probe_tool():
    import importlib.util

    spec = importlib.util.spec_from_file_location("anycubic_probe", PROBE_TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


PROBE_TOOL = Path(__file__).resolve().parents[2] / "tools" / "anycubic_probe.py"


@pytest.mark.skipif(not PROBE_TOOL.is_file(), reason="tools/ not in this checkout")
def test_probe_tool_decrypts_and_hides():
    tool = _probe_tool()
    key, iv, data = os.urandom(16), os.urandom(16), os.urandom(50)
    assert tool.decrypt_cbc(aes.encrypt_cbc(data, key, iv), key, iv) == data
    s = tool.Scrubber()
    s.add("192.0.2.10", "ip")
    s.add("SERIAL1", "cn")
    out = s(
        {
            "cn": "SERIAL1",
            "urls": {
                "fileUploadurl": "http://192.0.2.10:18910/gcode_upload?s=SECRET",
                "rtspUrl": "http://192.0.2.10:18088/flv",
            },
            "project": {"filename": ".3mf_temp/My Secret Part_plate(01).gcode", "progress": 5},
            "msg": "printer SERIAL1 at 10.1.2.3",
            "usn": "uuid:fdm:A4-E8-8D-00-11-22",
        }
    )
    text = json.dumps(out)
    for secret in ("SERIAL1", "192.0.2.10", "SECRET", "My Secret", "10.1.2.3", "A4-E8"):
        assert secret not in text
    assert out["urls"]["rtspUrl"] == "http://<ip>:18088/flv"
    assert out["project"] == {"filename": ".3mf_temp/<file1>.gcode", "progress": 5}


@needs_profiles
def test_kobra_s1_max_is_built_in(lib):  # noqa: F811
    m = catalog.model("orca:Anycubic Kobra S1 Max 0.4 nozzle")
    assert m["protocol"] == "anycubic" and m["vendor"] == "Anycubic"
    flat = m["machine_flat"]
    assert flat["printable_area"] == ["0x0", "350x0", "350x350", "0x350"] and flat["printable_height"] == "350"
    assert flat["printer_model"] == "Anycubic Kobra S1 Max" and flat["nozzle_type"] == "hardened_steel"
    # a value Orca 2.4.1 / 2.4.2 refuse stays out, the S1's is kept
    assert "printer_flush_multiplier" not in flat and flat["retraction_distances_when_cut"] == ["18"]
    # the S1's process and filament profiles
    assert m["quality"]["standard"] == "0.20mm Standard @Anycubic Kobra S1 0.4 nozzle"
    assert "Anycubic PLA @Anycubic Kobra S1 0.4 nozzle" in [f["name"] for f in catalog.system_filaments(lib, m)]
    assert any(
        x["id"] == "orca:Anycubic Kobra S1 Max 0.4 nozzle" and x["protocol"] == "anycubic"
        for x in machines.machine_list(lib)
    )
    # the crashing wipe_tower_extruder is dropped from the flattened process
    assert "wipe_tower_extruder" not in lib.flat("process", m["quality"]["standard"])
