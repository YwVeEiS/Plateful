from app.engine import nozzle, slicer
from app.printers.bambu import BambuAdapter
from tests.test_machines import lib, needs_profiles  # noqa: F401


def test_apply_keeps_shape():
    m = {"nozzle_type": ["brass", "brass"], "nozzle_hrc": "0"}
    nozzle.apply(m, "hardened_steel")
    assert m == {"nozzle_type": ["hardened_steel", "hardened_steel"], "nozzle_hrc": "55"}
    m = {"nozzle_type": "brass"}
    nozzle.apply(m, None)
    assert m == {"nozzle_type": "brass"}


def test_effective_type():
    assert nozzle.effective_type({"nozzle_type": "stainless_steel"}, {"nozzle": {"type": "brass"}}) == "stainless_steel"
    assert nozzle.effective_type({}, {"nozzle": {"type": "hardened_steel"}}) == "hardened_steel"
    assert nozzle.effective_type({}, {"nozzle": {"type": "HS01"}}) is None
    assert nozzle.effective_type(None, None) is None


def test_abrasive():
    fils = [
        {"required_nozzle_HRC": ["3"]},
        {"required_nozzle_HRC": ["40"]},
        {},
        {"required_nozzle_HRC": ["3"], "filament_type": ["PA-CF"]},
        {"name": "Generic PETG-GF @System"},
        {"filament_type": ["PLA"], "name": "Fancy PLA CFX"},
    ]
    assert nozzle.abrasive(fils, {"nozzle_type": ["brass"]}, None) == [1, 3, 4]
    assert nozzle.abrasive(fils, {"nozzle_type": ["brass"]}, "hardened_steel") == []
    assert nozzle.abrasive(fils, {"nozzle_type": ["stainless_steel"]}, None) == [1, 3, 4]
    assert nozzle.abrasive(fils, {"nozzle_type": ["hardened_steel"], "nozzle_hrc": "55"}, None) == []


def test_bambu_reports_nozzle():
    a = BambuAdapter({"id": 1, "model": "bambu_p1s", "host": "127.0.0.1"}, lambda *x: None)
    st = a._normalize({"gcode_state": "IDLE", "nozzle_diameter": "0.60", "nozzle_type": "hardened_steel"})  # noqa: SLF001
    assert st["nozzle"] == {"diameter": "0.6", "type": "hardened_steel"}


@needs_profiles
def test_variant(lib):  # noqa: F811
    assert nozzle.variant(lib, "bambu_p1s", "0.4") is None
    assert nozzle.variant(lib, "bambu_p1s", "0.6") == "orca:Bambu Lab P1S 0.6 nozzle"
    assert nozzle.variant(lib, "snapmaker_u1", "0.6") == "orca:Snapmaker U1 (0.6 nozzle)"
    assert nozzle.variant(lib, "orca:Bambu Lab P1S 0.6 nozzle", "0.4") == "bambu_p1s"
    assert nozzle.variant(lib, "bambu_p1s", "0.33") is None


@needs_profiles
def test_cf_filament_needs_hard_nozzle(lib):  # noqa: F811
    cf = lib.flat("filament", "Bambu PLA-CF @BBL X1C")
    p1s = lib.flat("machine", "Bambu Lab P1S 0.4 nozzle", "BBL")
    assert nozzle.abrasive([cf], p1s, "brass") == [0]
    assert nozzle.abrasive([cf], p1s, "hardened_steel") == []
    assert slicer  # imported for the fixture
