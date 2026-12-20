"""Adaptive bed mesh (engine/bedmesh.py): BED_MESH_CALIBRATE limited to the first layer."""

import io
import zipfile

from app.engine import bedmesh, slicer

U1_AREA = "; printable_area = 0.5x1,270.5x1,270.5x271,0.5x271\n"


def _gcode(square: tuple[float, float, float, float], mesh_line: str, area: str = U1_AREA) -> bytes:
    """Start G-code with a purge line and the mesh line, a first layer drawing `square`, a second layer elsewhere."""
    x0, y0, x1, y1 = square
    return (
        "; HEADER_BLOCK_START\n; HEADER_BLOCK_END\n"
        "G28\nM83\n"
        f"{mesh_line}\n"
        "G1 X0.5 Y1 F6000\nG1 X200 Y1 E20 ; purge line, before the first layer\n"
        ";LAYER_CHANGE\n;Z:0.2\nG1 Z0.2\n"
        f"G0 X{x0} Y{y0}\n"
        f"G1 X{x1} Y{y0} E1.2\nG1 X{x1} Y{y1} E1.2\nG1 X{x0} Y{y1} E1.2\nG1 X{x0} Y{y0} E1.2\n"
        f"G1 X{x1 + 40} Y{y1 + 40} F9000 ; travel, no extrusion\n"
        "G1 E-0.8 ; retract\n"
        ";LAYER_CHANGE\n;Z:0.4\nG1 X260 Y260 E3\n"
        "; CONFIG_BLOCK_START\n" + area + "; CONFIG_BLOCK_END\n"
    ).encode()


def _mesh(data: bytes) -> list[str]:
    return [ln for ln in data.decode().splitlines() if ln.startswith("BED_MESH_CALIBRATE")]


def _params(line: str) -> dict[str, str]:
    return dict(p.split("=", 1) for p in line.split()[1:])


def test_first_layer_box_only_counts_first_layer_extrusions():
    data = _gcode((100, 110, 140, 150), "BED_MESH_CALIBRATE PROBE_COUNT=11,11")
    assert bedmesh.first_layer_box(data) == (100, 110, 140, 150)
    assert bedmesh.printable_area(data) == (0.5, 1, 270.5, 271)


def test_rewrite_keeps_z_offset():
    out = bedmesh.adapt(_gcode((100, 110, 140, 150), "BED_MESH_CALIBRATE PROBE_COUNT=11,11 Z_OFFSET=-0.07   "))
    (line,) = _mesh(out)
    p = _params(line)
    assert p == {"MESH_MIN": "95,105", "MESH_MAX": "145,155", "PROBE_COUNT": "3,3", "Z_OFFSET": "-0.07"}
    assert line.endswith("Z_OFFSET=-0.07")


def test_rewrite_without_z_offset():
    (line,) = _mesh(bedmesh.adapt(_gcode((100, 100, 200, 160), "BED_MESH_CALIBRATE PROBE_COUNT=11,11")))
    assert _params(line) == {"MESH_MIN": "95,95", "MESH_MAX": "205,165", "PROBE_COUNT": "5,4"}


def test_small_part_in_a_corner():
    # 10 × 10 mm right at the front left: at least 30 mm, kept 10 mm from the bed's edge
    (line,) = _mesh(bedmesh.adapt(_gcode((3, 4, 13, 14), "BED_MESH_CALIBRATE PROBE_COUNT=11,11")))
    p = _params(line)
    assert p["MESH_MIN"] == "10.5,11" and p["MESH_MAX"] == "40.5,41" and p["PROBE_COUNT"] == "3,3"


def test_small_part_at_the_far_edge():
    (line,) = _mesh(bedmesh.adapt(_gcode((262, 262, 268, 268), "BED_MESH_CALIBRATE PROBE_COUNT=11,11")))
    p = _params(line)
    assert p["MESH_MIN"] == "230.5,231" and p["MESH_MAX"] == "260.5,261"


def test_part_over_the_whole_bed():
    (line,) = _mesh(bedmesh.adapt(_gcode((2, 3, 269, 270), "BED_MESH_CALIBRATE PROBE_COUNT=11,11 Z_OFFSET=-0.07")))
    p = _params(line)
    assert p["MESH_MIN"] == "10.5,11" and p["MESH_MAX"] == "260.5,261"
    assert p["PROBE_COUNT"] == "11,11" and p["Z_OFFSET"] == "-0.07"


def test_every_mesh_line_and_old_limits_replaced():
    lines = "BED_MESH_CALIBRATE PROBE_COUNT=11,11 Z_OFFSET=-0.07\nBED_MESH_CALIBRATE ADAPTIVE=1 MESH_MIN=1,1"
    out = _mesh(bedmesh.adapt(_gcode((100, 100, 150, 150), lines)))
    assert len(out) == 2
    assert all(ln.count("MESH_MIN") == 1 and "ADAPTIVE" not in ln for ln in out)


def test_bed_from_the_model_when_the_gcode_has_none():
    data = _gcode((100, 100, 150, 150), "BED_MESH_CALIBRATE", area="")
    assert bedmesh.adapt(data) == data  # no bed known: unchanged
    (line,) = _mesh(bedmesh.adapt(data, (0, 0, 200, 200)))
    assert _params(line)["MESH_MAX"] == "155,155"


def test_unchanged_without_mesh_line_or_first_layer():
    data = _gcode((100, 100, 150, 150), "G29")
    assert bedmesh.adapt(data) == data
    no_layers = b"BED_MESH_CALIBRATE PROBE_COUNT=11,11\nG1 X10 Y10 E1\n" + U1_AREA.encode()
    assert bedmesh.adapt(no_layers) == no_layers


def test_absolute_extrusion():
    data = (
        "M82\nG92 E0\nBED_MESH_CALIBRATE\n;LAYER_CHANGE\n"
        "G1 X50 Y60\nG1 X90 Y60 E2\nG1 X90 Y100 E4\nG1 X120 Y120 E4\nG1 X60 Y70\nG92 E0\nG1 X60 Y90 E1\n"
        ";LAYER_CHANGE\n" + U1_AREA
    ).encode()
    assert bedmesh.first_layer_box(data) == (50, 60, 90, 100)


def _collect(tmp_path, monkeypatch, data: bytes, adaptive: bool) -> bytes:
    w = tmp_path / ("on" if adaptive else "off")
    w.mkdir()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Metadata/plate_1.gcode", data)
    (w / "result.gcode.3mf").write_bytes(buf.getvalue())
    monkeypatch.setattr(slicer.gcode, "insert_thumbnails", lambda d, _pngs: d)
    job = slicer.SliceJob(
        source=tmp_path / "x.stl",
        source_name="x.stl",
        model_id="snapmaker_u1",
        workdir=w,
        thumbnail=b"png",
        adaptive_mesh=adaptive,
    )
    slicer.collect(job)
    return (w / "print.gcode").read_bytes()


def test_collect_switch(tmp_path, monkeypatch):
    data = _gcode((100, 100, 150, 150), "BED_MESH_CALIBRATE PROBE_COUNT=11,11 Z_OFFSET=-0.07")
    assert _collect(tmp_path, monkeypatch, data, adaptive=False) == data
    (line,) = _mesh(_collect(tmp_path, monkeypatch, data, adaptive=True))
    assert "MESH_MIN=95,95" in line and line.endswith("Z_OFFSET=-0.07")


def test_printer_setting(client, admin):
    """On by default; only "off" is stored."""
    from .test_klipper_lanes import _printer, _settings

    pid = _printer(model="snapmaker_u1", settings={"plate": "textured"})
    r = client.patch(f"/api/printers/{pid}", json={"adaptive_mesh": False})
    assert r.status_code == 200, r.text
    assert _settings(pid)["adaptive_mesh"] is False
    assert client.patch(f"/api/printers/{pid}", json={"adaptive_mesh": True}).status_code == 200
    assert "adaptive_mesh" not in _settings(pid)
