"""Own profiles: reading, resolving for a printer (with fallback profile), API."""

import io
import json
import zipfile
from pathlib import Path

import pytest

from app import config, userprofiles
from app.engine import slicer

APP_PROFILES = Path("/Applications/Snapmaker Orca.app/Contents/Resources/profiles")
needs_profiles = pytest.mark.skipif(not APP_PROFILES.is_dir(), reason="Orca-Profile fehlen")

BAMBU_PLA = {
    "type": "filament",
    "name": "Material4Print PLA",
    "inherits": "Generic PLA",
    "from": "User",
    "filament_settings_id": ["Material4Print PLA"],
    "version": "2.1.0.4",
    "is_custom_defined": "0",
    "nozzle_temperature": ["215"],
    "pressure_advance": ["0.03"],
    "enable_pressure_advance": ["1"],
    "filament_max_volumetric_speed": ["18"],
    "cool_plate_temp": ["40"],
    "filament_start_gcode": ["; filament start gcode\nM106 P3 S150\n"],
    "post_process": ["rm -rf /"],
}
ORCA_PROCESS = {
    "name": "0.20 Standard @Snapmaker U1 (0.4 nozzle) - optimized",
    "inherits": "0.20 Standard @Snapmaker U1 (0.4 nozzle)",
    "from": "User",
    "print_settings_id": "x",
    "wall_loops": "4",
    "sparse_infill_density": "25%",
}


@pytest.fixture()
def lib(monkeypatch):
    monkeypatch.setattr(config, "ORCA_PROFILES", str(APP_PROFILES))
    monkeypatch.setattr("app.engine.library._library", None)
    return slicer.library()


def test_clean_data_drops_meta_and_dangerous_keys():
    d = userprofiles.clean_data(BAMBU_PLA)
    assert "name" not in d and "inherits" not in d and "filament_settings_id" not in d and "version" not in d
    assert "post_process" not in d
    assert d["nozzle_temperature"] == ["215"]
    assert userprofiles.clean_data({"a": 1, "b": True, "Bad Key": "x", "c": {"x": 1}}) == {"a": "1", "b": "1"}


def test_detect_kind():
    assert userprofiles.detect_kind(BAMBU_PLA) == "filament"
    assert userprofiles.detect_kind(ORCA_PROCESS) == "process"
    assert userprofiles.detect_kind({"printable_area": ["0x0"]}) == "machine"
    assert userprofiles.detect_kind({"x": "1"}) is None
    assert userprofiles.detect_kind({"x": "1"}, "Snapmaker/filament/a.json") == "filament"
    assert userprofiles.detect_kind({"x": "1"}, "print/a.json") == "process"


def test_parse_bundle():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("bundle_structure.json", json.dumps({"bundle_id": "x"}))
        z.writestr("filament/Material4Print PLA.json", json.dumps(BAMBU_PLA))
        z.writestr("process/opt.json", json.dumps(ORCA_PROCESS))
        z.writestr("machine/m.json", json.dumps({"printable_area": ["0x0"], "name": "M"}))
        z.writestr("filament/kaputt.json", "{nicht json")
    items = userprofiles.parse_upload("paket.orca_filament", buf.getvalue())
    ok = [i for i in items if not i.get("skip")]
    assert {(i["kind"], i["name"]) for i in ok} == {
        ("filament", "Material4Print PLA"),
        ("process", ORCA_PROCESS["name"]),
        ("machine", "M"),
    }
    assert {i["reason"] for i in items if i.get("skip")} == {"not_json"}


@needs_profiles
def test_resolve_bambu_filament_on_u1(lib):
    data = userprofiles.clean_data(BAMBU_PLA)
    # "Generic PLA" also exists at Snapmaker for the U1: take that one, but not the Bambu G-code
    base, fallback, foreign = userprofiles._base(lib, "snapmaker_u1", "filament", "Generic PLA", data)
    assert not fallback and foreign and base["compatible_printers"] == ["Snapmaker U1 (0.4 nozzle)"]
    flat = userprofiles.apply_data(base, data, "filament", foreign)
    assert flat["nozzle_temperature"] == ["215"] and flat["pressure_advance"] == ["0.03"]
    assert "M106 P3" not in json.dumps(flat.get("filament_start_gcode"))
    # unknown base profile: the printer's matching filament
    base, fallback, foreign = userprofiles._base(lib, "snapmaker_u1", "filament", "Gibt es nicht", data)
    assert fallback and foreign and "Snapmaker U1 (0.4 nozzle)" in base["compatible_printers"]
    # on the P1S the base profile fits: the G-code stays
    base, fallback, foreign = userprofiles._base(lib, "bambu_p1s", "filament", "Generic PLA", data)
    assert not fallback and not foreign
    flat = userprofiles.apply_data(base, data, "filament", foreign)
    assert "M106 P3" in json.dumps(flat["filament_start_gcode"])


@needs_profiles
def test_resolve_orca_u1_process_name(lib):
    data = userprofiles.clean_data(ORCA_PROCESS)
    base, fallback, foreign = userprofiles._base(lib, "snapmaker_u1", "process", ORCA_PROCESS["inherits"], data)
    assert not fallback and not foreign and base["name"] == "0.20mm Standard @Snapmaker U1 (0.4 nozzle)"
    flat = userprofiles.apply_data(base, data, "process", foreign)
    assert flat["wall_loops"] == "4" and flat["sparse_infill_density"] == "25%"
    # on the P1S: fallback with a matching layer height
    base, fallback, _ = userprofiles._base(lib, "bambu_p1s", "process", ORCA_PROCESS["inherits"], data)
    assert fallback and "Bambu Lab P1S 0.4 nozzle" in base["compatible_printers"]


def test_api_import_edit_delete(client, admin):
    r = client.post(
        "/api/profiles/import",
        files={"file": ("Material4Print PLA.json", json.dumps(BAMBU_PLA).encode(), "application/json")},
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["imported"]) == 1
    # the same file again: updated instead of duplicated
    r = client.post(
        "/api/profiles/import",
        files={"file": ("Material4Print PLA.json", json.dumps(BAMBU_PLA).encode(), "application/json")},
    )
    assert len(r.json()["updated"]) == 1
    profs = client.get("/api/profiles").json()["profiles"]
    assert len(profs) == 1 and profs[0]["editable"] and profs[0]["kind"] == "filament"
    pid = profs[0]["id"]
    r = client.put(
        f"/api/profiles/{pid}",
        json={"name": "M4P PLA", "values": {"nozzle_temperature": 220, "textured_plate_temp": 60}},
    )
    assert r.status_code == 200, r.text
    r = client.put(f"/api/profiles/{pid}", json={"values": {"nozzle_temperature": 999}})
    assert r.status_code == 400
    r = client.put(f"/api/profiles/{pid}", json={"values": {"pressure_advance": None}})
    assert r.status_code == 200
    from app import db

    conn = db.connect()
    stored = json.loads(conn.execute("SELECT data FROM user_profiles WHERE id = ?", (pid,)).fetchone()[0])
    assert stored["nozzle_temperature"] == "220" and stored["textured_plate_temp_initial_layer"] == "60"
    assert "pressure_advance" not in stored
    assert client.delete(f"/api/profiles/{pid}").status_code == 200
    assert client.get("/api/profiles").json()["profiles"] == []


def test_api_other_user_cannot_edit(client, admin):
    r = client.post(
        "/api/profiles/import", files={"file": ("p.json", json.dumps(ORCA_PROCESS).encode(), "application/json")}
    )
    pid = r.json()["imported"][0]["id"]
    from app import db

    conn = db.connect()
    conn.execute("UPDATE user_profiles SET user_id = NULL WHERE id = ?", (pid,))
    conn.execute("UPDATE users SET role = 'user'")
    assert client.put(f"/api/profiles/{pid}", json={"values": {"wall_loops": 3}}).status_code == 403
    assert client.get("/api/profiles").json()["profiles"][0]["editable"] is False


@needs_profiles
def test_api_create_and_get(client, admin, lib):
    r = client.post(
        "/api/profiles",
        json={
            "kind": "filament",
            "name": "Mein PLA",
            "inherits": "Snapmaker PLA Basic @U1",
            "values": {"nozzle_temperature": 210},
        },
    )
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    assert (
        client.post(
            "/api/profiles", json={"kind": "filament", "name": "Mein PLA", "inherits": "Snapmaker PLA Basic @U1"}
        ).status_code
        == 409
    )
    assert (
        client.post("/api/profiles", json={"kind": "filament", "name": "X", "inherits": "Gibt es nicht"}).status_code
        == 400
    )
    d = client.get(f"/api/profiles/{pid}?model=snapmaker_u1").json()
    assert d["set"] == {"nozzle_temperature": 210} and not d["fallback"]
    assert d["defaults"]["textured_plate_temp"] == 65
    bases = client.get("/api/profiles/bases?kind=process").json()["bases"]
    assert any(b["name"] == "0.20mm Standard @Snapmaker U1 (0.4 nozzle)" for b in bases)


@needs_profiles
def test_build_command_uses_own_profiles(tmp_path, lib):
    src = tmp_path / "a.stl"
    src.write_bytes(b"solid a\nendsolid a\n")
    proc = lib.flat("process", "0.20mm Standard @Snapmaker U1 (0.4 nozzle)", "Snapmaker")
    proc["wall_loops"] = "7"
    fil = lib.flat("filament", "Snapmaker PLA Basic @U1")
    fil["nozzle_temperature"] = ["199"]
    job = slicer.SliceJob(
        source=src,
        source_name="a.stl",
        model_id="snapmaker_u1",
        workdir=tmp_path / "w",
        filaments=["Snapmaker PLA Basic @U1", "Snapmaker PLA Basic @U1"],
        process_profile=proc,
        filament_data=[None, fil],
    )
    job.workdir.mkdir()
    slicer.build_command(job)
    p = json.loads((job.workdir / "process.json").read_text())
    f1 = json.loads((job.workdir / "filament_1.json").read_text())
    f2 = json.loads((job.workdir / "filament_2.json").read_text())
    assert p["wall_loops"] == "7" and "curr_bed_type" in p
    assert f1["nozzle_temperature"] != ["199"] and f2["nozzle_temperature"] == ["199"]


@needs_profiles
def test_unknown_process_base_keeps_layer_height(lib):
    base, fallback, _ = userprofiles._base(
        lib, "snapmaker_u1", "process", "0.08 Phantom @Snapmaker U1 (0.4 nozzle)", {"wall_loops": "3"}
    )
    assert fallback and base["layer_height"] == "0.08"
    base, _, _ = userprofiles._base(lib, "snapmaker_u1", "process", "0.20 High Quality @Snapmaker U1 (0.4 nozzle)", {})
    assert base["name"] == "0.20mm High Quality @Snapmaker U1 (0.4 nozzle)"
    base, _, _ = userprofiles._base(lib, "bambu_p1s", "process", "0.16 vase", {})
    assert float(base["layer_height"]) == 0.16
