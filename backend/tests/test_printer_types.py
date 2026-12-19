"""The TypedDicts in app/printers/types.py describe what the adapters really deliver (code audit E3).

mypy checks the literals in the adapters; these tests check the states the adapters build at runtime from recorded
printer data: every key is declared, the values are plain JSON (TypedDicts are dicts, nothing else changes).
"""

import json

from app.printers import base, qidibox
from app.printers.anycubic import AnycubicAdapter
from app.printers.bambu import BambuAdapter
from app.printers.manager import ADAPTERS
from app.printers.types import Capabilities, PrinterState, Tool

from . import test_anycubic, test_klipper_lanes, test_prusalink, test_refill

STATE_KEYS = set(PrinterState.__annotations__)
TOOL_KEYS = set(Tool.__annotations__)


def _check(st: dict) -> None:
    assert type(st) is dict
    assert set(st) <= STATE_KEYS, set(st) - STATE_KEYS
    assert PrinterState.__required_keys__ <= set(st)
    for t in st["tools"]:
        assert type(t) is dict
        assert set(t) <= TOOL_KEYS, set(t) - TOOL_KEYS
        assert Tool.__required_keys__ <= set(t)
    assert json.loads(json.dumps(st)) == st  # plain JSON, nothing else in it


def test_empty_state_has_exactly_the_required_keys():
    st = base.empty_state()
    assert set(st) == PrinterState.__required_keys__
    _check(st)


def test_capabilities_are_all_declared():
    assert set(base.CAPABILITIES) == set(Capabilities.__annotations__)
    for cls in ADAPTERS.values():
        assert set(cls.CAPS) <= set(Capabilities.__annotations__), cls


def test_bambu_state():
    a = BambuAdapter({"id": 1, "model": "bambu_x1c", "host": "127.0.0.1"}, lambda *x: None)
    tray = {
        "id": "0",
        "tray_type": "PLA",
        "tray_color": "FF0000FF",
        "tray_uuid": "A1B2",
        "remain": 80,
        "tray_info_idx": "GFA00",
        "tray_weight": "1000",
    }
    st = a._normalize(  # noqa: SLF001
        {
            "gcode_state": "RUNNING",
            "layer_num": 3,
            "total_layer_num": 10,
            "mc_remaining_time": 12,
            "stg_cur": 0,
            "nozzle_diameter": "0.4",
            "nozzle_type": "hardened_steel",
            "hms": [{"attr": 1, "code": 2}],
            "ams": {"ams": [{"id": "0", "humidity": "4", "tray": [tray]}], "tray_exist_bits": "1", "tray_now": "0"},
            "vt_tray": {"tray_type": "PETG", "tray_color": "00FF00FF"},
            "lights_report": [{"node": "chamber_light", "mode": "on"}],
            "spd_lvl": 2,
            "spd_mag": 100,
            "cooling_fan_speed": "15",
            "s_obj": [1],
        }
    )
    assert st["status"] == "printing" and st["tools"][0]["humidity_level"] == 4
    _check(st)


def test_anycubic_state():
    a = test_anycubic._adapter()
    st = test_anycubic._feed(a, "info_printing", "tempature", "light_query", "ace_two_boxes", "extfilbox")
    assert isinstance(a, AnycubicAdapter) and st["tools"]
    _check(st)


def test_moonraker_states():
    _check(test_refill._norm(test_refill._u1(), test_refill._status(action=131)))
    a = test_klipper_lanes._adapter_for(lanes=4)
    st = test_refill._norm(a, {"print_stats": {"state": "standby"}, "webhooks": {"state": "ready"}})
    assert len(st["tools"]) == 4
    _check(st)


def test_prusalink_state():
    st = test_prusalink._adapter()._normalize({"printer": {"state": "PRINTING", "temp_nozzle": 215}}, None)  # noqa: SLF001
    _check(st)


def test_qidi_box_tools():
    variables = {"enable_box": 1, "box_count": 1, "slot0": 2, "filament_slot0": 1, "color_slot0": 1}
    tools = qidibox.tools(variables, {"types": {1: "PLA"}, "colors": {1: "#FF0000"}, "vendors": {}})
    _check({**base.empty_state(), "tools": tools})
