"""Profile library (engine/profiles.py): profiles Orca renamed keep working under their old name."""

import json

from app.engine.profiles import Library
from app.printers import slots


def _write(root, vendor, kind, name, **d):
    p = root / vendor / kind / f"{name}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"type": kind, "name": name, **d}))


def _lib(tmp_path):
    _write(
        tmp_path, "Snapmaker", "filament", "Snapmaker PLA @U1 base", instantiation="false", nozzle_temperature=["210"]
    )
    _write(
        tmp_path,
        "Snapmaker",
        "filament",
        "Snapmaker PLA @U1 0.4 nozzle",
        inherits="Snapmaker PLA @U1 base",
        renamed_from="Snapmaker PLA @U1",
        compatible_printers=["Snapmaker U1 (0.4 nozzle)"],
    )
    # renamed from a name another vendor still has: that one keeps the plain name, the vendor gets the new one
    _write(tmp_path, "OrcaFilamentLibrary", "filament", "Generic PLA", nozzle_temperature=["200"])
    _write(
        tmp_path,
        "Snapmaker",
        "filament",
        "Generic PLA @U1 0.4 nozzle",
        renamed_from="Generic PLA",
        nozzle_temperature=["205"],
    )
    _write(
        tmp_path,
        "Snapmaker",
        "process",
        "0.20mm Standard @Snapmaker U1 (0.4 nozzle)",
        layer_height="0.2",
        renamed_from="0.20 Standard @Snapmaker U1 (0.4 nozzle);0.20 Strength @Snapmaker U1 (0.4 nozzle)",
    )
    return Library(tmp_path)


def test_old_names_resolve_to_the_renamed_profile(tmp_path):
    lib = _lib(tmp_path)
    f = lib.flat("filament", "Snapmaker PLA @U1")
    assert f["name"] == "Snapmaker PLA @U1 0.4 nozzle" and f["nozzle_temperature"] == ["210"]
    assert lib.current("filament", "Snapmaker PLA @U1") == "Snapmaker PLA @U1 0.4 nozzle"
    assert lib.flat("filament", "Generic PLA")["nozzle_temperature"] == ["200"]
    assert lib.flat("filament", "Generic PLA", "Snapmaker")["nozzle_temperature"] == ["205"]
    assert lib.current("filament", "Generic PLA") == "Generic PLA"
    for old in ("0.20 Standard @Snapmaker U1 (0.4 nozzle)", "0.20 Strength @Snapmaker U1 (0.4 nozzle)"):
        assert lib.flat("process", old)["name"] == "0.20mm Standard @Snapmaker U1 (0.4 nozzle)"
    # lists only show the current names
    assert lib.names("filament") == ["Generic PLA", "Generic PLA @U1 0.4 nozzle", "Snapmaker PLA @U1 0.4 nozzle"]
    assert lib.compatible("filament", "Snapmaker U1 (0.4 nozzle)") == ["Snapmaker PLA @U1 0.4 nozzle"]
    assert lib.current("filament", "Unknown") == "Unknown"


def test_slot_shows_the_new_name(tmp_path, monkeypatch):
    from app.engine import slicer

    monkeypatch.setattr(slicer, "_library", _lib(tmp_path))
    entry = {"type": "PLA", "color": "#FFFFFF", "profile": {"name": "Snapmaker PLA @U1"}}
    assert slots.apply({"index": 0}, entry)["profile"] == {"name": "Snapmaker PLA @U1 0.4 nozzle"}
    own = {**entry, "profile": {"id": 3, "name": "Mein PLA"}}
    assert slots.apply({"index": 0}, own)["profile"] == {"id": 3, "name": "Mein PLA"}
