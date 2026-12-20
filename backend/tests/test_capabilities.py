"""Printer capabilities (D4): what a printer can do, from its model (catalog) and its connection (adapter),
delivered by /api/printers and /api/catalog instead of protocol or model checks outside printers/."""

import json

from app import db
from app.engine import catalog
from app.printers.anycubic import AnycubicAdapter
from app.printers.bambu import BambuAdapter
from app.printers.base import CAPABILITIES
from app.printers.manager import capabilities_for, manager
from app.printers.moonraker import MoonrakerAdapter
from app.printers.prusalink import PrusaLinkAdapter


def _noop(*_):
    return None


def _row(protocol: str, model: str, pid: int = 1) -> dict:
    return {"id": pid, "name": "P", "model": model, "protocol": protocol, "host": "127.0.0.1", "settings": {}}


def test_model_capabilities():
    u1, p1s, x1c = (catalog.capabilities(m) for m in ("snapmaker_u1", "bambu_p1s", "bambu_x1c"))
    assert u1["tool_offset"] and not p1s["tool_offset"]
    assert u1["gcode_flavor"] == "klipper" and p1s["gcode_flavor"] == "bambu"
    assert x1c["auto_flow_dynamics"] and not p1s["auto_flow_dynamics"]
    unknown = catalog.capabilities("nope")
    assert unknown == {
        "bed_size": None,
        "gcode_flavor": None,
        "auto_flow_dynamics": False,
        "tool_offset": False,
        "bed_mesh": False,
    }


def test_bed_size_from_the_profile(monkeypatch):
    flat = {"printable_area": ["0x0", "300x0", "300x250", "0x250"], "gcode_flavor": "marlin2"}
    monkeypatch.setitem(catalog.MODELS, "test_marlin", {**catalog.MODELS["snapmaker_u1"], "protocol": "x"})
    monkeypatch.setattr(catalog, "machine_flat", lambda m: flat)
    caps = catalog.capabilities("test_marlin")
    assert caps["bed_size"] == [300.0, 250.0] and caps["gcode_flavor"] == "marlin"


def test_bed_mesh_from_the_start_gcode(monkeypatch):
    flats = {
        "snapmaker_u1": {"machine_start_gcode": "G28\nBED_MESH_CALIBRATE PROBE_COUNT=11,11 Z_OFFSET=-0.07\n"},
        "bambu_p1s": {"machine_start_gcode": ["G28\nG29 A X{first_layer_print_min[0]}\n"]},
    }
    monkeypatch.setattr(
        catalog, "machine_flat", lambda m: flats["snapmaker_u1" if m["vendor"] == "Snapmaker" else "bambu_p1s"]
    )
    assert catalog.capabilities("snapmaker_u1")["bed_mesh"]
    assert not catalog.capabilities("bambu_p1s")["bed_mesh"]


def test_adapter_capabilities_per_protocol():
    bambu = BambuAdapter.static_capabilities(_row("bambu", "bambu_p1s"))
    assert bambu["can_remap"] and bambu["bed_level_option"] and bambu["timelapse_option"]
    assert not bambu["timelapse_default"] and bambu["plateful_books_usage"] and bambu["rfid_vendor"] == "Bambu Lab"
    assert bambu["filament_system"] == "ams" and bambu["skip_objects"] == "ids"
    klipper = MoonrakerAdapter.static_capabilities(_row("moonraker", "voron"))
    assert klipper["manual_lanes"] and klipper["spool_link"] and klipper["skip_objects"] == "defined"
    assert not klipper["can_remap"] and not klipper["bed_level_option"] and klipper["timelapse_default"]
    u1 = MoonrakerAdapter.static_capabilities(_row("moonraker", "snapmaker_u1"))
    assert not u1["manual_lanes"] and u1["bed_level_option"] and u1["filament_system"] == "toolchanger"
    assert not u1["can_remap"]  # only once the connected printer says it's a U1
    assert PrusaLinkAdapter.static_capabilities(_row("prusalink", "m")) == CAPABILITIES
    anycubic = AnycubicAdapter.static_capabilities(_row("anycubic", "m"))
    assert {k: v for k, v in anycubic.items() if CAPABILITIES[k] != v} == {
        "temp_control": True,
        "fan_control": "printing",
        "speed_levels": 3,
        "experimental": "anycubic",
    }


def test_control_capabilities_per_protocol():
    """What the printer page offers (D4/E8): the frontend asks these instead of the protocol."""
    bambu = BambuAdapter.static_capabilities(_row("bambu", "bambu_p1s"))
    assert bambu["jog"] and bambu["temp_control"] and bambu["timelapses"] and bambu["filament_load"]
    assert bambu["gcode_console"] == "send" and not bambu["macros"] and bambu["filament_unload"] == "current"
    assert bambu["fan_control"] == "always" and bambu["speed_levels"] == 4 and bambu["experimental"] is None
    klipper = MoonrakerAdapter.static_capabilities(_row("moonraker", "voron"))
    assert klipper["jog"] and klipper["temp_control"] and klipper["timelapses"] and klipper["macros"]
    assert klipper["gcode_console"] == "log" and klipper["filament_unload"] == "slot"
    assert klipper["fan_control"] == "always" and klipper["speed_levels"] == 4
    prusa = PrusaLinkAdapter.static_capabilities(_row("prusalink", "m"))
    assert not prusa["jog"] and not prusa["temp_control"] and prusa["gcode_console"] is None
    assert not prusa["filament_load"] and prusa["fan_control"] is None and prusa["speed_levels"] == 0


def test_moonraker_runtime_capabilities():
    a = MoonrakerAdapter(_row("moonraker", "voron"), _noop)
    assert not a.capabilities()["can_remap"]
    a._u1 = True  # noqa: SLF001
    caps = a.capabilities()
    assert caps["can_remap"] and not caps["manual_lanes"] and caps["timelapse_option"]
    a._u1, a._box = False, True  # noqa: SLF001
    caps = a.capabilities()
    assert caps["can_remap"] and caps["filament_system"] == "qidi_box" and caps["manual_lanes"]
    assert caps["experimental"] == "qidi"


def test_capabilities_for_without_adapter():
    caps = capabilities_for(_row("bambu", "bambu_x1c"))
    assert caps["can_remap"] and caps["auto_flow_dynamics"] and caps["gcode_flavor"] == "bambu"
    assert capabilities_for(None)["timelapse_default"]  # unknown printer: as before, look for a video
    assert capabilities_for(_row("unknown", "m"))["can_remap"] is False


def test_api_delivers_capabilities(client, admin):
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host, settings) VALUES ('U1', 'snapmaker_u1', 'moonraker', "
            "'x', ?)",
            (json.dumps({}),),
        ).lastrowid
    finally:
        conn.close()
    a = MoonrakerAdapter(_row("moonraker", "snapmaker_u1", pid), _noop)
    manager.adapters[pid] = a
    manager.rows[pid] = a.printer
    try:
        a._u1 = True  # noqa: SLF001
        p = next(x for x in client.get("/api/printers").json()["printers"] if x["id"] == pid)
        assert p["capabilities"]["can_remap"] and p["capabilities"]["tool_offset"]
        assert client.get(f"/api/printers/{pid}").json()["capabilities"]["filament_system"] == "toolchanger"
    finally:
        manager.adapters.pop(pid, None)
        manager.rows.pop(pid, None)
    models = client.get("/api/catalog").json()["models"]
    assert models["bambu_p1s"]["capabilities"]["bed_level_option"]
    assert models["snapmaker_u1"]["capabilities"]["tool_offset"]
    assert not models["snapmaker_u1"]["capabilities"]["manual_lanes"]
