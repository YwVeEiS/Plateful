"""Pre-print check (B3): what the backend hands to lib/precheck.js, Orca's own warnings and the AMS humidity."""

from app.engine.slicer import orca_warnings
from app.printers.bambu import BambuAdapter, _humidity

INFO = """<?xml version="1.0" encoding="UTF-8"?>
<config>
  <plate>
    <metadata key="index" value="1"/>
    <filament id="1" type="PLA" color="#000000" used_m="16.36" used_g="49.59" />
    <warning msg="bed_temperature_too_high_than_filament" level="1" error_code ="1000C001"  />
  </plate>
  <plate>
    <metadata key="index" value="2"/>
    <warning msg="not_support_traditional_timelapse" level="1" error_code ="1000C003"  />
  </plate>
</config>"""


def test_orca_warnings_of_the_plate():
    assert orca_warnings(INFO, 1) == [
        {"code": "orca", "msg": "bed_temperature_too_high_than_filament", "error_code": "1000C001", "level": 1}
    ]
    assert [w["msg"] for w in orca_warnings(INFO, 2)] == ["not_support_traditional_timelapse"]
    assert orca_warnings(INFO, 3) == []


def test_orca_warnings_from_the_log_once():
    log = "[info] got warnings: Floating regions\n[info] got warnings: Floating regions\n"
    out = orca_warnings("", 1, log)
    assert [w["msg"] for w in out] == ["Floating regions"]
    assert out[0]["error_code"] is None


def test_orca_warnings_nothing():
    assert orca_warnings('<config><plate><metadata key="index" value="1"/></plate></config>', 1) == []
    assert orca_warnings("", 1, "") == []


def test_humidity_level_and_percent():
    assert _humidity({"humidity": "2", "humidity_raw": "47"}) == {"humidity_level": 2, "humidity": 47}
    assert _humidity({"humidity": "5"}) == {"humidity_level": 5, "humidity": None}
    assert _humidity({"humidity": "9", "humidity_raw": "x"}) == {"humidity_level": None, "humidity": None}
    assert _humidity({}) == {"humidity_level": None, "humidity": None}


def test_ams_tools_carry_humidity():
    a = BambuAdapter({"id": 1, "model": "bambu_p1s", "host": "127.0.0.1"}, lambda *x: None)
    st = a._normalize(
        {
            "gcode_state": "IDLE",
            "ams": {
                "ams": [
                    {
                        "id": "0",
                        "humidity": "1",
                        "humidity_raw": "61",
                        "tray": [{"id": "0", "tray_type": "PETG", "tray_color": "FFFFFFFF"}],
                    },
                    {"id": "1", "humidity": "4", "tray": [{"id": "0", "tray_type": "PLA"}]},
                ]
            },
            "vt_tray": {"tray_type": "TPU"},
        }
    )
    by = {t["label"]: t for t in st["tools"]}
    assert (by["A1"]["humidity_level"], by["A1"]["humidity"]) == (1, 61)
    assert (by["B1"]["humidity_level"], by["B1"]["humidity"]) == (4, None)
    assert "humidity_level" not in by["ext"]  # the external spool has no AMS
