from pathlib import Path

import pytest

from app import config, userprofiles
from app.engine import catalog, machines, slicer

APP_PROFILES = Path("/Applications/Snapmaker Orca.app/Contents/Resources/profiles")
needs_profiles = pytest.mark.skipif(not APP_PROFILES.is_dir(), reason="Orca profiles missing")


@pytest.fixture()
def lib(monkeypatch):
    monkeypatch.setattr(config, "ORCA_PROFILES", str(APP_PROFILES))
    monkeypatch.setattr("app.engine.library._library", None)
    machines.clear_cache()
    catalog._filament_cache.clear()  # noqa: SLF001
    return slicer.library()


MK4S = {
    "printer_notes": "PRINTER_VENDOR_PRUSA3D\nPRINTER_MODEL_MK4S\n",
    "nozzle_diameter": ["0.4"],
    "single_extruder_multi_material": "0",
    "printer_model": "MK4S",
}


@pytest.mark.parametrize(
    "cond,expected",
    [
        ("", True),
        ("printer_notes=~/.*MK4S.*/ and nozzle_diameter[0]==0.4", True),
        ("printer_notes=~/.*MK4S.*/ and nozzle_diameter[0]==0.6", False),
        ("printer_notes=~/.*COREONE.*/ or nozzle_diameter[0]==0.4", True),
        ("printer_notes!~/.*MK4S.*/", False),
        ("! single_extruder_multi_material", True),
        ('printer_model=="MK4S" and (nozzle_diameter[0]>0.3)', True),
        ("nonsense ==", False),
    ],
)
def test_condition(cond, expected):
    assert machines.condition_matches(cond, MK4S) is expected


def test_unknown_model():
    assert not catalog.known("orca:")
    assert not catalog.known("whatever")
    assert catalog.known("snapmaker_u1")


@needs_profiles
def test_orca_models(lib):
    m = catalog.model("orca:Voron 2.4 350 0.4 nozzle")
    assert m["protocol"] == "moonraker" and m["output"] == "gcode" and m["vendor"] == "Voron"
    assert m["quality"]["standard"] == "0.20mm Standard @Voron"
    assert catalog.pick_filament(lib, "orca:Voron 2.4 350 0.4 nozzle", "PETG") == "Generic PETG @System"
    big = catalog.model("orca:Voron 2.4 350 0.6 nozzle")
    assert "0.6 nozzle" in big["quality"]["standard"]
    a1 = catalog.model("orca:Bambu Lab A1 0.4 nozzle")
    assert a1["protocol"] == "bambu" and a1["output"] == "gcode.3mf"
    assert a1["quality"]["standard"] == "0.20mm Standard @BBL A1"
    prusa = catalog.model("orca:Prusa MK4 0.4 nozzle")
    assert prusa["quality"]["standard"] == "0.20mm Standard @MK4"


@needs_profiles
def test_machine_list(lib):
    ms = machines.machine_list(lib)
    ids = {m["id"] for m in ms}
    assert "orca:Voron 2.4 350 0.4 nozzle" in ids
    assert all(catalog.known(i) for i in list(ids)[:20])


@needs_profiles
def test_import_printer_profile(client, admin, lib):
    body = (
        '{"type": "machine", "name": "My Ender", "inherits": "Creality Ender-3 V3 SE 0.4 nozzle", '
        '"print_host": "192.0.2.1", "printhost_apikey": "secret", "printable_height": "200"}'
    )
    r = client.post("/api/profiles/import", files={"file": ("e.json", body, "application/json")})
    assert r.status_code == 200, r.text
    pid = r.json()["imported"][0]["id"]
    m = catalog.model(f"user:{pid}")
    assert m["label"] == "My Ender" and m["vendor"] == "Creality" and m["machine_flat"]["printable_height"] == "200"
    assert "print_host" not in m["machine_flat"] or m["machine_flat"]["print_host"] != "192.0.2.1"
    own = [x for x in client.get("/api/catalog/machines").json()["machines"] if x.get("own")]
    assert own and own[0]["id"] == f"user:{pid}"
    assert userprofiles.detect_kind({"type": "machine"}) == "machine"
