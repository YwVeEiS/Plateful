"""B2: explain what a printer reports (Bambu HMS / print_error, Klipper text, unknown)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.printers import errors

BUILD = Path(__file__).resolve().parent.parent / "docker" / "build-hms.py"


def _bambu_file(path, lang, hms, err=()):
    doc = {
        "result": 0,
        "data": {
            "device_hms": {"ver": 1, lang: [{"ecode": c, "intro": t} for c, t in hms]},
            "device_error": {"ver": 1, lang: [{"ecode": c, "intro": t} for c, t in err]},
        },
    }
    path.write_text(json.dumps(doc), encoding="utf-8")


@pytest.fixture()
def hms(tmp_path, monkeypatch):
    """Bambu Studio-style source files → build-hms.py → HMS_DIR (no network)."""
    src = tmp_path / "src"
    src.mkdir()
    for lang, nozzle, bed in (
        ("de", "Die Düsentemperatur ist abnormal.", "Störung der Heizbetttemperatur"),
        ("en", "The nozzle temperature is abnormal.", "Heatbed temperature malfunction"),
    ):
        _bambu_file(src / f"hms_{lang}_22E.json", lang, [("0300020000010001", nozzle)], [("03008009", bed)])
        # H2D words it differently (two nozzles)
        _bambu_file(
            src / f"hms_{lang}_094.json", lang, [("0300020000010001", "Left " + nozzle), ("0700200000020001", "AMS A")]
        )
    out = tmp_path / "out"
    subprocess.run([sys.executable, str(BUILD), str(out), "--src", str(src)], check=True, capture_output=True)
    monkeypatch.setenv("HMS_DIR", str(out))
    errors.reload()
    yield out
    errors.reload()


def test_build_keeps_only_differences(hms):
    d = json.loads((hms / "hms_de.json").read_text(encoding="utf-8"))
    assert d["source"]["license"] == "AGPL-3.0"
    assert d["base"]["hms"]["0300020000010001"] == "Die Düsentemperatur ist abnormal."  # P2S first
    assert d["base"]["hms"]["0700200000020001"] == "AMS A"
    assert d["types"]["094"]["hms"] == {"0300020000010001": "Left Die Düsentemperatur ist abnormal."}
    assert "22E" not in d["types"] or not d["types"]["22E"]


def test_bambu_hms_code(hms):
    st = {"status": "paused", "message": "03000200_00010001"}
    r = errors.explain(st, "bambu", "01P00A000000000", "de")
    [it] = r["items"]
    assert it["kind"] == "hms"
    assert it["display"] == "0300_0200_0001_0001"
    assert it["text"] == "Die Düsentemperatur ist abnormal."
    assert it["topic"] == "nozzle_heater"
    assert it["wiki"] == "https://e.bambulab.com/index.php?e=0300020000010001&s=device_hms&lang=de"
    # model with its own wording; English
    it = errors.explain(st, "bambu", "094000000000000", "en")["items"][0]
    assert it["text"] == "Left The nozzle temperature is abnormal."


def test_bambu_print_error_and_several_hms(hms):
    st = {"status": "error", "error": "bambu_03008009", "message": "03000200_00010001;07002000_00020001"}
    items = errors.explain(st, "bambu", None, "en")["items"]
    assert [i["kind"] for i in items] == ["print_error", "hms", "hms"]
    assert items[0]["text"] == "Heatbed temperature malfunction"
    assert items[0]["topic"] == "bed_heater"
    assert items[2]["topic"] == "ams"


def test_bambu_unknown_code_keeps_code_and_link(hms):
    it = errors.explain({"message": "0C000300_0003000B"}, "bambu", None, "de")["items"][0]
    assert it["text"] is None
    assert it["display"] == "0C00_0300_0003_000B"
    assert it["topic"] == "camera"
    assert "e=0C0003000003000B&" in it["wiki"]


def test_without_hms_files(tmp_path, monkeypatch):
    monkeypatch.setenv("HMS_DIR", str(tmp_path / "missing"))
    monkeypatch.setattr(errors, "_ASSETS", tmp_path / "missing2")
    errors.reload()
    it = errors.explain({"message": "03000200_00010001"}, "bambu", None, "de")["items"][0]
    errors.reload()
    assert it["text"] is None and it["wiki"]


@pytest.mark.parametrize(
    "text,key,params",
    [
        ("Heater extruder not heating at expected rate", "heater_not_heating", {"heater": "extruder"}),
        ("Heater heater_bed not heating at expected rate", "heater_not_heating", {"heater": "heater_bed"}),
        ("MCU 'mcu' shutdown: ADC out of range", "thermistor", {}),
        ("Move out of range: 300.000 10.000 5.000 [0.000]", "move_out_of_range", {}),
        ("Must home axis first: 10.000 10.000 0.300 [0.000]", "must_home", {}),
        ("Lost communication with MCU 'mcu'", "mcu", {}),
        ("Extrude below minimum temp", "extrude_cold", {}),
        ("Filament Sensor e0_sensor: runout detected", "filament_runout", {}),
        ("Endstop x still triggered after retract", "endstop", {"axis": "x"}),
    ],
)
def test_klipper_text(text, key, params):
    r = errors.explain({"status": "error", "error": text}, "moonraker")
    [it] = r["items"]
    assert it == {"kind": "klipper", "key": key, "params": params, "raw": text}


def test_klipper_unknown_and_duplicates():
    st = {"status": "paused", "error": "Something odd", "message": "Something odd"}
    assert errors.explain(st, "moonraker")["items"] == [{"kind": "unknown", "raw": "Something odd"}]
    assert errors.explain({"status": "printing"}, "moonraker")["items"] == []
    assert errors.explain({"error": "print_failed"}, "bambu")["items"] == [{"kind": "unknown", "raw": "print_failed"}]


def test_explain_endpoint(client, admin, hms, monkeypatch):
    from app.printers.manager import manager

    st = {"status": "paused", "message": "03000200_00010001"}
    monkeypatch.setattr(
        manager,
        "public",
        lambda pid: {"id": pid, "protocol": "bambu", "serial": "01P", "state": st} if pid == 7 else None,
    )
    r = client.get("/api/printers/7/explain?lang=en")
    assert r.status_code == 200
    assert r.json()["items"][0]["text"] == "The nozzle temperature is abnormal."
    assert client.get("/api/printers/8/explain").status_code == 404
    assert client.get("/api/printers/7/explain?lang=xx").json()["items"][0]["text"].startswith("Die Düse")
