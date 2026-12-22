"""3MF with settings of another printer: only take the shape settings."""

import json
import zipfile
from pathlib import Path

import pytest

from app import config
from app.engine import catalog, slicer

APP_PROFILES = Path("/Applications/Snapmaker Orca.app/Contents/Resources/profiles")


def test_same_printer():
    assert catalog.same_printer("snapmaker_u1", "Snapmaker U1")
    assert catalog.same_printer("snapmaker_u1", "Snapmaker U1 (0.4 nozzle)")
    assert catalog.same_printer("bambu_x1c", "Bambu Lab X1 Carbon")
    assert catalog.same_printer("bambu_p1s", "Bambu Lab P1S 0.4 nozzle")
    assert catalog.same_printer("snapmaker_u1", None)
    assert not catalog.same_printer("snapmaker_u1", "Bambu Lab P2S")
    assert not catalog.same_printer("bambu_p1s", "Bambu Lab X1 Carbon")
    assert not catalog.same_printer("bambu_x1c", "Snapmaker U1")


@pytest.mark.skipif(not APP_PROFILES.is_dir(), reason="Orca-Profile fehlen")
def test_foreign_takes_only_design(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ORCA_PROFILES", str(APP_PROFILES))
    monkeypatch.setattr("app.engine.library._library", None)
    src = tmp_path / "p.3mf"
    project = {
        "printer_model": "Bambu Lab P2S",
        "layer_height": "0.16",
        "wall_loops": "5",
        "brim_type": "outer_only",
        "default_acceleration": ["10000", "10000"],
        "travel_speed": ["600", "600"],
        "hot_plate_temp": ["55"],
    }
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("Metadata/project_settings.config", json.dumps(project))
    job = slicer.SliceJob(
        source=src,
        source_name="p.3mf",
        model_id="snapmaker_u1",
        workdir=tmp_path / "w",
        plate_type="smooth",
        filaments=["Snapmaker PLA Basic @U1"],
        use_creator=True,
        creator_foreign=True,
    )
    job.workdir.mkdir()
    monkeypatch.setattr(slicer.files3d, "prepare_project", lambda a, b, *r: b.write_bytes(a.read_bytes()))
    cmd = slicer.build_command(job)
    assert any("process.json" in c for c in cmd)
    process = json.loads((job.workdir / "process.json").read_text())
    assert process["layer_height"] == "0.16"
    assert process["wall_loops"] == "5"
    assert process["brim_type"] == "outer_only"
    assert process["default_acceleration"] != ["10000", "10000"]
    assert process["travel_speed"] != ["600", "600"]
    fil = json.loads((job.workdir / "filament_1.json").read_text())
    assert fil["hot_plate_temp"] != ["55"]
