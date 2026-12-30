"""Bed temperature for the chosen plate (engine/bedtemps.py, profiles.py): a PETG print on the X1C's SuperTack plate
heated the bed to 40 °C because the profile's parents were taken from another vendor and lost the SuperTack value."""

import asyncio
import json
import re
import zipfile
from pathlib import Path

import pytest

from app import config
from app.engine import bedtemps, catalog, files3d, slicer
from app.engine.profiles import Library

from .test_adaptive import APP_ORCA, cube, stl
from .test_machines import APP_PROFILES, lib  # noqa: F401

needs_profiles = pytest.mark.skipif(not APP_PROFILES.is_dir(), reason="Orca profiles missing")
ST = "Supertack Plate"


def _write(root, vendor, kind, name, **d):
    p = root / vendor / kind / f"{name}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"type": kind, "name": name, **d}))


# --- profile resolution ------------------------------------------------------------------------------


def test_parents_come_from_the_profiles_own_vendor(tmp_path):
    # the alphabetically first vendor has base profiles of the same name without SuperTack and with type PET
    _write(tmp_path, "Afinia", "filament", "fdm_filament_common", cool_plate_temp=["60"], filament_start_gcode=["A"])
    _write(tmp_path, "Anker", "filament", "fdm_filament_pet", inherits="fdm_filament_common", filament_type=["PET"])
    _write(tmp_path, "BBL", "filament", "fdm_filament_common", supertack_plate_temp=["45"], filament_start_gcode=["B"])
    _write(tmp_path, "BBL", "filament", "fdm_filament_pet", inherits="fdm_filament_common", supertack_plate_temp=["70"])
    _write(tmp_path, "BBL", "filament", "Bambu PETG HF @base", inherits="fdm_filament_pet", filament_type=["PETG"])
    _write(tmp_path, "BBL", "filament", "Bambu PETG HF @BBL X1C", inherits="Bambu PETG HF @base")
    d = Library(tmp_path).flat("filament", "Bambu PETG HF @BBL X1C")
    assert d["supertack_plate_temp"] == ["70"]
    assert d["filament_type"] == ["PETG"]
    assert d["filament_start_gcode"] == ["B"]
    assert "cool_plate_temp" not in d


def test_a_parent_missing_in_the_vendor_comes_from_orcas_library(tmp_path):
    _write(tmp_path, "Afinia", "filament", "fdm_filament_pla", filament_type=["PLA"], hot_plate_temp=["60"])
    _write(
        tmp_path, "OrcaFilamentLibrary", "filament", "fdm_filament_pla", filament_type=["PLA"], hot_plate_temp=["55"]
    )
    _write(tmp_path, "Z-Bolt", "filament", "Z-Bolt PLA", inherits="fdm_filament_pla")
    assert Library(tmp_path).flat("filament", "Z-Bolt PLA")["hot_plate_temp"] == ["55"]


# --- filling the plate's keys ------------------------------------------------------------------------


def test_profile_value_stays():
    fd = {"filament_type": ["PETG"], "supertack_plate_temp": ["75"], "supertack_plate_temp_initial_layer": ["72"]}
    assert bedtemps.fill_profile(fd, ST) is False
    assert fd["supertack_plate_temp"] == ["75"] and fd["supertack_plate_temp_initial_layer"] == ["72"]


@pytest.mark.parametrize(
    "material,plate,want",
    [
        ("PETG", ST, "70"),
        ("PET", ST, "70"),  # Bambu's older name for PETG
        ("PLA", ST, "45"),
        ("PET-CF", ST, "80"),
        ("PLA", "Cool Plate", "35"),
        ("ABS", "Engineering Plate", "90"),
        ("PC", "High Temp Plate", "110"),
        ("TPU", "Textured PEI Plate", "35"),
    ],
)
def test_missing_key_gets_bambus_value_for_the_material(material, plate, want):
    fd = {"filament_type": [material]}
    assert bedtemps.fill_profile(fd, plate) is False
    keys = catalog.PLATE_TEMP_KEYS[plate]
    assert fd[keys[0]] == [want] and fd[keys[1]] == [want]


def test_only_one_layer_set_takes_the_other():
    fd = {"filament_type": ["PLA"], "supertack_plate_temp": ["50"], "supertack_plate_temp_initial_layer": ["0"]}
    assert bedtemps.fill_profile(fd, ST) is False
    assert fd["supertack_plate_temp_initial_layer"] == ["50"]


def test_unsuitable_plate_warns_and_heats_to_the_normal_temperature():
    fd = {"filament_type": ["PLA"], "eng_plate_temp": ["0"], "eng_plate_temp_initial_layer": ["0"]}
    fd["textured_plate_temp"] = ["58"]
    assert bedtemps.fill_profile(fd, "Engineering Plate") is True
    assert fd["eng_plate_temp"] == ["58"] and fd["eng_plate_temp_initial_layer"] == ["58"]


def test_unsuitable_plate_is_never_heated_beyond_what_it_is_made_for():
    fd = {"filament_type": ["ABS"], "supertack_plate_temp": ["0"], "textured_plate_temp": ["90"]}
    assert bedtemps.fill_profile(fd, ST) is True
    assert fd["supertack_plate_temp"] == ["80"]  # hottest SuperTack value of any Bambu filament (PET-CF)
    fd = {"filament_type": ["PETG"], "cool_plate_temp": ["0"], "textured_plate_temp": ["70"]}
    assert bedtemps.fill_profile(fd, "Cool Plate") is True
    assert fd["cool_plate_temp"] == ["45"]


def test_missing_key_where_bambu_marks_the_plate_unsuitable():
    fd = {"filament_type": ["ABS"], "textured_plate_temp": ["95"]}
    assert bedtemps.fill_profile(fd, ST) is True
    assert fd["supertack_plate_temp"] == ["80"]


def test_project_values_per_filament():
    cfg = {
        "filament_settings_id": ["a", "b", "c"],
        "filament_type": ["PETG", "PLA", "ABS"],
        "supertack_plate_temp": ["", "50", "0"],
        "textured_plate_temp": ["70", "55", "90"],
    }
    assert bedtemps.fill_project(cfg, ST) == [2]
    assert cfg["supertack_plate_temp"] == ["70", "50", "80"]
    assert cfg["supertack_plate_temp_initial_layer"] == ["70", "50", "80"]


def test_swap_takes_the_materials_value_not_the_cool_plates():
    # the project held PLA, the printer has PETG whose profile lacks SuperTack: 70, not PETG's cool plate value (0)
    cfg = {
        "filament_settings_id": ["Generic PLA"],
        "filament_type": ["PLA"],
        "supertack_plate_temp": ["45"],
        "supertack_plate_temp_initial_layer": ["45"],
        "cool_plate_temp": ["35"],
    }
    prof = {"filament_type": ["PETG"], "cool_plate_temp": ["0"]}
    files3d.swap_filament(cfg, 0, prof, "Generic PETG")
    assert cfg["supertack_plate_temp"] == ["70"] and cfg["supertack_plate_temp_initial_layer"] == ["70"]


def test_swap_to_a_material_bambu_marks_unsuitable_warns():
    # the project held PLA (SuperTack 45), the printer has ABS whose profile lacks the key: not 45 silently
    cfg = {"filament_settings_id": ["Generic PLA"], "filament_type": ["PLA"], "supertack_plate_temp": ["45"]}
    files3d.swap_filament(cfg, 0, {"filament_type": ["ABS"], "textured_plate_temp": ["90"]}, "Generic ABS")
    assert cfg["supertack_plate_temp"] == ["0"]
    assert bedtemps.fill_project(cfg, ST) == [0]
    assert cfg["supertack_plate_temp"] == ["80"]


def test_textured_and_smooth_take_each_other():
    # a printer with only a smooth plate (Snapmaker A350): its profiles have textured 0
    fd = {"filament_type": ["PLA"], "textured_plate_temp": ["0"], "hot_plate_temp": ["65"]}
    fd["hot_plate_temp_initial_layer"] = ["65"]
    assert bedtemps.fill_profile(fd, "Textured PEI Plate") is False
    assert fd["textured_plate_temp"] == ["65"] and fd["textured_plate_temp_initial_layer"] == ["65"]


def test_unknown_material_gets_its_normal_temperature_without_a_warning():
    fd = {"filament_type": ["PCTG"], "textured_plate_temp": ["75"]}
    assert bedtemps.fill_profile(fd, ST) is False
    assert fd["supertack_plate_temp"] == ["75"]


# --- with the engine's profiles ----------------------------------------------------------------------

# plate × material on the Bambu printers: (other layers = first layer, plate unsuitable)
BAMBU = {
    "PLA": {"textured": 55, "smooth": 55, "supertack": 45, "cool": 35, "engineering": (55, True)},
    "PETG": {"textured": 70, "smooth": 70, "supertack": 70, "cool": (45, True), "engineering": 70},
    "ABS": {"textured": 90, "smooth": 90, "supertack": (80, True), "cool": (45, True), "engineering": 90},
    "ASA": {"textured": 100, "smooth": 100, "supertack": (80, True), "cool": (45, True), "engineering": 100},
    "TPU": {"textured": 35, "smooth": 35, "supertack": (35, True), "cool": 30, "engineering": 30},
    "PC": {"textured": 110, "smooth": 110, "supertack": (80, True), "cool": (45, True), "engineering": 110},
    "PA": {"textured": 100, "smooth": 100, "supertack": (80, True), "cool": (45, True), "engineering": 100},
    "PET-CF": {"textured": 100, "smooth": 100, "supertack": 80, "cool": (45, True), "engineering": 80},
}
U1 = {"PLA": 65, "PETG": 80, "ABS": 90, "ASA": 90, "TPU": 35, "PC": 100, "PA": 100}


def _cases():
    for model in ("bambu_x1c", "bambu_p1s"):
        for mat, plates in BAMBU.items():
            for plate, want in plates.items():
                temp, bad = want if isinstance(want, tuple) else (want, False)
                if model == "bambu_p1s" and mat == "PC" and temp == 110:
                    temp = 100  # the P1S has its own PC profile ("Generic PC @BBL P1S")
                yield model, mat, plate, temp, bad
    for mat, want in U1.items():
        for plate in ("textured", "smooth"):
            yield "snapmaker_u1", mat, plate, want, False


@needs_profiles
@pytest.mark.parametrize("model,material,plate,want,unsuitable", list(_cases()))
def test_bed_temperature_per_plate_and_material(lib, model, material, plate, want, unsuitable):  # noqa: F811
    name = catalog.pick_filament(lib, model, material)
    fd = lib.flat("filament", name)
    orca = catalog.PLATES[plate]
    assert bedtemps.fill_profile(fd, orca) is unsuitable
    keys = catalog.PLATE_TEMP_KEYS[orca]
    assert (float(fd[keys[0]][0]), float(fd[keys[1]][0])) == (want, want), name


@needs_profiles
def test_bambu_profiles_keep_their_own_supertack_value(lib):  # noqa: F811
    for name in ("Bambu PETG HF @BBL X1C", "Bambu PETG Basic @BBL X1C", "Bambu PLA Basic @BBL X1C"):
        d = lib.flat("filament", name)
        assert d["filament_type"] != ["PET"]
        assert float(d["supertack_plate_temp"][0]) >= 45, name
        assert lib.flat("filament", name) == lib.flat("filament", name, "BBL")


@needs_profiles
def test_ui_default_matches_the_sliced_temperature(lib):  # noqa: F811
    fd = lib.flat("filament", "Generic ABS")
    assert catalog.advanced_defaults({}, fd, "supertack")["bed_temperature"] == 80


@needs_profiles
@pytest.mark.parametrize(
    "material,plate,want,warn", [("PETG", "supertack", "70", False), ("ABS", "supertack", "80", True)]
)
def test_build_command_writes_the_plates_temperature(tmp_path, lib, material, plate, want, warn):  # noqa: F811
    src = tmp_path / "cube.stl"
    src.write_bytes(stl(cube()))
    name = catalog.pick_filament(lib, "bambu_x1c", material)
    job = slicer.SliceJob(src, "cube.stl", "bambu_x1c", tmp_path / "w", filaments=[name], plate_type=plate)
    job.workdir.mkdir()
    slicer.build_command(job)
    f1 = json.loads((job.workdir / "filament_1.json").read_text())
    assert f1["supertack_plate_temp"] == [want] and f1["supertack_plate_temp_initial_layer"] == [want]
    warnings = slicer._warnings(job).get("warnings", [])
    assert ({"code": "bed_unsuitable", "filaments": [0], "plate": plate} in warnings) is warn


@pytest.mark.skipif(not APP_ORCA.exists() or not APP_PROFILES.is_dir(), reason="Orca missing")
def test_orca_heats_the_supertack_plate_for_petg(tmp_path, monkeypatch, lib):  # noqa: F811
    monkeypatch.setattr(config, "ORCA_BIN", str(APP_ORCA))
    src = tmp_path / "cube.stl"
    src.write_bytes(stl(cube()))
    edit = [{"src": 0, "m": [1, 0, 0, 0, 1, 0, 0, 0, 1, 128, 128, 0]}]
    job = slicer.SliceJob(
        src,
        "cube.stl",
        "bambu_x1c",
        tmp_path,
        filaments=["Bambu PETG HF @BBL X1C"],
        plate_type="supertack",
        edit=edit,
    )
    asyncio.run(slicer.run(job))
    with zipfile.ZipFile(Path(tmp_path) / "result.gcode.3mf") as z:
        text = z.read("Metadata/plate_1.gcode").decode(errors="ignore")
    assert re.search(r"^M190 S70\b", text, re.M)
    assert "; supertack_plate_temp = 70" in text


@needs_profiles
def test_project_settings_get_the_plates_temperature(tmp_path, lib):  # noqa: F811
    # "settings from the file": the project's filament values go to Orca, they lack the SuperTack keys
    src = tmp_path / "p.3mf"
    project = {
        "printer_model": "Bambu Lab X1 Carbon",
        "filament_settings_id": ["Bambu PETG HF @BBL X1C", "Bambu ABS @BBL X1C"],
        "filament_type": ["PETG", "ABS"],
        "filament_colour": ["#FFFFFF", "#000000"],
        "textured_plate_temp": ["70", "90"],
        "textured_plate_temp_initial_layer": ["70", "90"],
    }
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("Metadata/project_settings.config", json.dumps(project))
    job = slicer.SliceJob(
        src,
        "p.3mf",
        "bambu_x1c",
        tmp_path / "w",
        filaments=["Bambu PETG HF @BBL X1C", "Bambu ABS @BBL X1C"],
        plate_type="supertack",
        use_creator=True,
    )
    job.workdir.mkdir()
    slicer.build_command(job)
    with zipfile.ZipFile(job.workdir / "input.3mf") as z:
        cfg = json.loads(z.read("Metadata/project_settings.config"))
    assert cfg["supertack_plate_temp"] == ["70", "80"]
    assert cfg["supertack_plate_temp_initial_layer"] == ["70", "80"]
    assert {"code": "bed_unsuitable", "filaments": [1], "plate": "supertack"} in slicer._warnings(job)["warnings"]
