import struct
import zipfile

import pytest

from app import config, samples

# a cube 10 × 10 × 10 mm from 12 triangles, outward-facing (counter-clockwise)
V = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0), (0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)]
F = [
    (0, 2, 1),
    (0, 3, 2),
    (4, 5, 6),
    (4, 6, 7),
    (0, 1, 5),
    (0, 5, 4),
    (1, 2, 6),
    (1, 6, 5),
    (2, 3, 7),
    (2, 7, 6),
    (3, 0, 4),
    (3, 4, 7),
]


def write_stl(path):
    data = bytearray(b"\0" * 80 + struct.pack("<I", len(F)))
    for f in F:
        data += struct.pack("<12f2x", 0, 0, 0, *[c for i in f for c in V[i]])
    path.write_bytes(bytes(data))


def write_3mf(path):
    verts = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in V)
    tris = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in F)
    model = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
        f'<resources><object id="1" type="model"><mesh><vertices>{verts}</vertices><triangles>{tris}</triangles>'
        '</mesh></object><object id="2" type="model"><components>'
        '<component objectid="1" transform="2 0 0 0 1 0 0 0 1 0 0 0"/></components></object></resources>'
        '<build><item objectid="2" transform="1 0 0 0 1 0 0 0 1 100 50 0"/></build></model>'
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", model)


@pytest.fixture()
def models(tmp_path, monkeypatch):
    d = tmp_path / "handy_models"
    d.mkdir()
    write_stl(d / "OrcaToleranceTest.stl")
    write_3mf(d / "3DBenchy.3mf")
    monkeypatch.setattr(config, "ORCA_MODELS", str(d))
    return d


def test_default_dir_next_to_profiles():
    from pathlib import Path

    assert Path(config.ORCA_MODELS).name == "handy_models"


def test_load_3mf_applies_transforms(models):
    tris = samples.load_triangles(models / "3DBenchy.3mf")
    assert len(tris) == 12
    xs = [t[i] for t in tris for i in (0, 3, 6)]
    ys = [t[i] for t in tris for i in (1, 4, 7)]
    assert (min(xs), max(xs)) == (100, 120)  # scaled ×2 by the component, moved by the build item
    assert (min(ys), max(ys)) == (50, 60)


def test_render_png():
    png = samples.render_png([tuple(c for i in f for c in V[i]) for f in F], 64, (200, 100, 50))
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    w, h = struct.unpack(">II", png[16:24])
    assert (w, h) == (64, 64)
    with pytest.raises(ValueError):
        samples.render_png([], 64, (0, 0, 0))


def test_list_only_present(client, admin, models):
    r = client.get("/api/samples")
    assert r.status_code == 200
    ids = [m["id"] for m in r.json()["models"]]
    assert ids == ["benchy", "tolerance"]  # catalogue order, missing files left out
    benchy = r.json()["models"][0]
    assert benchy["license"] == "CC0 1.0" and benchy["name"] == "3DBenchy.3mf"
    assert benchy["learn"] is True and benchy["next"] is None
    assert r.json()["models"][1]["next"] == "/more/calibrate"  # tolerance test → fit calibration (K2)


def test_learn_group():
    learn = [s.id for s in samples.CATALOG if s.learn]
    assert learn == ["benchy", "orca-cube", "voron-cube", "tolerance", "stringhell"]
    assert all(s.license for s in samples.CATALOG if s.learn)  # only models with a known free licence
    assert samples.learn_info("3DBenchy.3mf") == {"id": "benchy", "title": "3DBenchy", "next": None}
    assert samples.learn_info("Stanford_Bunny.3mf") is None  # test model, but not for learning
    assert samples.learn_info("Clip.stl") is None and samples.learn_info(None) is None


def test_list_without_orca(client, admin, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ORCA_MODELS", str(tmp_path / "missing"))
    assert client.get("/api/samples").json() == {"models": []}


def test_needs_login(client, models):
    assert client.get("/api/samples").status_code == 401


def test_thumbnail_cached(client, admin, models, tmp_path):
    r = client.get("/api/samples/tolerance/thumb.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    cached = list((tmp_path / "samples").glob("tolerance-*.png"))
    assert len(cached) == 1 and cached[0].read_bytes() == r.content
    assert client.get("/api/samples/nope/thumb.png").status_code == 404


def test_take_stores_file_once(client, admin, models):
    r = client.post("/api/samples/benchy")
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["name"] == "3DBenchy.3mf" and f["ext"] == ".3mf"
    assert client.post("/api/samples/benchy").json()["id"] == f["id"]  # same file again: no copy
    assert [x["id"] for x in client.get("/api/files").json()["files"]] == [f["id"]]
    assert client.get(f"/api/files/{f['id']}/model").content == (models / "3DBenchy.3mf").read_bytes()
    assert client.post("/api/samples/nope").status_code == 404
    assert not list(config.FILES_DIR.glob(".sample-*"))


def test_prepare_drops_bambu_app_without_project_settings(models, tmp_path):
    """Orca 2.4.1 and 2.4.2 crash on Bambu files without project settings (its own test models) unless the line is gone."""
    from app.engine import files3d

    src = tmp_path / "bambu.3mf"
    with zipfile.ZipFile(models / "3DBenchy.3mf") as z:
        model = z.read("3D/3dmodel.model").decode()
    model = model.replace(
        "<resources>",
        '<metadata name="Application">BambuStudio-2.1.0-alpha</metadata>'
        '<metadata name="BambuStudio:3mfVersion">1</metadata><resources>',
    )
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("3D/3dmodel.model", model)
    dst = tmp_path / "out.3mf"
    files3d.prepare_project(src, dst)
    with zipfile.ZipFile(dst) as z:
        out = z.read("3D/3dmodel.model").decode()
    assert "BambuStudio-2.1.0" not in out and "BambuStudio:3mfVersion" in out
    assert len(samples._3mf(dst)) == 12
    # with project settings the file stays as it is
    with zipfile.ZipFile(src, "a") as z:
        z.writestr(files3d.PROJECT_CFG, "{}")
    files3d.prepare_project(src, dst)
    with zipfile.ZipFile(dst) as z:
        assert "BambuStudio-2.1.0" in z.read("3D/3dmodel.model").decode()


def test_prepare_keeps_default_support_filament(models, tmp_path):
    """Bambu Studio's `*_filament = 0` ("default"): walls and infill need ≥ 1 in Orca, the supports keep 0.
    Support in filament 1 meant a filament change and a purge on every layer (31 h instead of 3.5 h)."""
    import json

    from app.engine import files3d

    src = tmp_path / "bambu.3mf"
    with zipfile.ZipFile(models / "3DBenchy.3mf") as z:
        model = z.read("3D/3dmodel.model")
    keys = (
        "wall_filament",
        "sparse_infill_filament",
        "solid_infill_filament",
        "support_filament",
        "support_interface_filament",
    )
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("3D/3dmodel.model", model)
        z.writestr(files3d.PROJECT_CFG, json.dumps({k: "0" for k in keys}))
    dst = tmp_path / "out.3mf"
    files3d.prepare_project(src, dst)
    with zipfile.ZipFile(dst) as z:
        cfg = json.loads(z.read(files3d.PROJECT_CFG))
    assert [cfg[k] for k in keys] == ["1", "1", "1", "0", "0"]


def test_swap_filament_puts_the_chosen_material_in():
    """Settings from the file, but the file has PETG where the printer holds PLA: the PLA profile replaces it,
    also in Bambu's lists per nozzle variant (filament_self_index); the colour stays."""
    from app.engine import files3d

    cfg = {
        "filament_settings_id": ["Bambu PLA Basic", "Bambu PETG HF"],
        "filament_type": ["PLA", "PETG"],
        "filament_ids": ["GFA00", "GFG02"],
        "filament_colour": ["#FFFFFF", "#BC0900"],
        "filament_self_index": ["1", "2", "2"],
        "nozzle_temperature": ["220", "245", "245"],
        "hot_plate_temp": ["55", "70"],
        "supertack_plate_temp": ["45", "70"],
    }
    prof = {
        "name": "Generic PLA",
        "filament_type": ["PLA"],
        "filament_id": "GFL99",
        "nozzle_temperature": ["215"],
        "hot_plate_temp": ["60"],
        "filament_colour": ["#000000"],
    }
    files3d.swap_filament(cfg, 1, prof, "Generic PLA")
    assert cfg["filament_settings_id"] == ["Bambu PLA Basic", "Generic PLA"]
    assert cfg["filament_type"] == ["PLA", "PLA"] and cfg["filament_ids"] == ["GFA00", "GFL99"]
    assert cfg["nozzle_temperature"] == ["220", "215", "215"] and cfg["hot_plate_temp"] == ["55", "60"]
    assert cfg["supertack_plate_temp"] == ["45", "45"]  # missing in the profile: from the other PLA
    assert cfg["filament_colour"] == ["#FFFFFF", "#BC0900"]
