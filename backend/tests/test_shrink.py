"""Shrinkage compensation (K2): Plateful scales the model itself, Orca's CLI only takes the values into its settings."""

import json
import re
import struct
import zipfile
from pathlib import Path

import pytest

from app import config
from app.engine import calib, scene, slicer

APP_PROFILES = Path("/Applications/Snapmaker Orca.app/Contents/Resources/profiles")
needs_profiles = pytest.mark.skipif(not APP_PROFILES.is_dir(), reason="Orca-Profile fehlen")
BED = {"printable_area": ["0x0", "270x0", "270x270", "0x270"]}


@pytest.fixture()
def lib(monkeypatch):
    monkeypatch.setattr(config, "ORCA_PROFILES", str(APP_PROFILES))
    monkeypatch.setattr("app.engine.library._library", None)
    return slicer.library()


def _cube(path: Path, s: float = 20.0) -> None:
    v = [(x, y, z) for x in (0, s) for y in (0, s) for z in (0, s)]
    faces = [
        (0, 1, 3),
        (0, 3, 2),
        (4, 6, 7),
        (4, 7, 5),
        (0, 4, 5),
        (0, 5, 1),
        (2, 3, 7),
        (2, 7, 6),
        (0, 2, 6),
        (0, 6, 4),
        (1, 5, 7),
        (1, 7, 3),
    ]
    with open(path, "wb") as f:
        f.write(b"\0" * 80 + struct.pack("<I", len(faces)))
        for t in faces:
            f.write(struct.pack("<3f", 0, 0, 0) + b"".join(struct.pack("<3f", *v[i]) for i in t) + b"\0\0")


def _transforms(path: Path) -> list[list[float]]:
    with zipfile.ZipFile(path) as z:
        text = z.read("3D/3dmodel.model").decode()
    return [[float(x) for x in t.split()] for t in re.findall(r'<item\b[^>]*\btransform="([^"]*)"', text)]


def test_shrink_scale_from_profiles():
    fils = [{"filament_shrink": ["98%"], "filament_shrinkage_compensation_z": ["99.5%"]}]
    sx, sz = slicer.shrink_scale(fils)
    assert sx == pytest.approx(100 / 98) and sz == pytest.approx(100 / 99.5)
    # Orca gets 100 %: a later version that applies the values itself must not scale twice
    assert fils == [{"filament_shrink": ["100%"], "filament_shrinkage_compensation_z": ["100%"]}]
    assert slicer.shrink_scale([{"filament_shrink": "100%"}, {}]) is None
    assert slicer.shrink_scale([{"filament_shrink": ["nil"]}]) is None
    # like Orca only when all filaments agree
    two = [{"filament_shrink": ["98%"]}, {"filament_shrink": ["99%"]}]
    assert slicer.shrink_scale(two) is None and two[1]["filament_shrink"] == ["100%"]
    assert slicer.shrink_scale([{"filament_shrink": ["98%"]}, {"filament_shrink": "98%"}])[0] == pytest.approx(100 / 98)


def test_scale_project_around_the_item(tmp_path):
    calib.build("shrink", tmp_path / "a.3mf", BED, {})
    scene.scale_project(tmp_path / "a.3mf", tmp_path / "b.3mf", 1.02, 1.01)
    (t,) = _transforms(tmp_path / "b.3mf")
    assert t[0] == pytest.approx(1.02) and t[4] == pytest.approx(1.02) and t[8] == pytest.approx(1.01)
    assert t[9:] == pytest.approx([135, 135, 0])  # stays where it was
    # a turned item: the world axes get the factors
    src = tmp_path / "a.3mf"
    with zipfile.ZipFile(src) as z:
        text = (
            z.read("3D/3dmodel.model")
            .decode()
            .replace('transform="1 0 0 0 1 0 0 0 1 135', 'transform="0 1 0 -1 0 0 0 0 1 135')
        )
    with zipfile.ZipFile(tmp_path / "c.3mf", "w") as z:
        z.writestr("3D/3dmodel.model", text)
    scene.scale_project(tmp_path / "c.3mf", tmp_path / "d.3mf", 2, 3)
    assert _transforms(tmp_path / "d.3mf")[0] == pytest.approx([0, 2, 0, -2, 0, 0, 0, 0, 3, 135, 135, 0])


@needs_profiles
def test_build_command_scales_stl(tmp_path, lib):
    src = tmp_path / "cube.stl"
    _cube(src)
    fil = lib.flat("filament", "Generic PLA")
    fil["filament_shrink"] = ["98%"]
    job = slicer.SliceJob(
        source=src,
        source_name="cube.stl",
        model_id="snapmaker_u1",
        workdir=tmp_path / "w",
        filaments=["Generic PLA"],
        filament_data=[fil],
    )
    job.workdir.mkdir()
    cmd = slicer.build_command(job)
    inp = Path(cmd[-1])
    assert inp.suffix == ".3mf" and not (job.workdir / "cube.stl").exists()
    t = _transforms(inp)[0]
    assert t[0] == pytest.approx(100 / 98, abs=1e-5) and t[4] == pytest.approx(100 / 98, abs=1e-5) and t[8] == 1
    f1 = json.loads((job.workdir / "filament_1.json").read_text())
    assert f1["filament_shrink"] == ["100%"]


@needs_profiles
def test_build_command_without_shrink_keeps_stl(tmp_path, lib):
    src = tmp_path / "cube.stl"
    _cube(src)
    job = slicer.SliceJob(
        source=src, source_name="cube.stl", model_id="snapmaker_u1", workdir=tmp_path / "w", filaments=["Generic PLA"]
    )
    job.workdir.mkdir()
    assert slicer.build_command(job)[-1].endswith("cube.stl")


@needs_profiles
@pytest.mark.parametrize("kind,scaled", [("shrink", True), ("pa", False)])
def test_calibration_tests_keep_their_shape(tmp_path, lib, kind, scaled):
    """Towers keep their heights (they are the values); the shrinkage test prints with the profile's compensation."""
    src = tmp_path / "t.3mf"
    calib.build("shrink", src, BED, {})
    fil = lib.flat("filament", "Generic PLA")
    fil["filament_shrink"] = ["99%"]
    job = slicer.SliceJob(
        source=src,
        source_name="t.3mf",
        model_id="snapmaker_u1",
        workdir=tmp_path / "w",
        filaments=["Generic PLA"],
        filament_data=[fil],
        calib={"kind": kind, "params": {}},
    )
    job.workdir.mkdir()
    t = _transforms(Path(slicer.build_command(job)[-1]))[0]
    assert t[0] == pytest.approx(100 / 99 if scaled else 1, abs=1e-5)
