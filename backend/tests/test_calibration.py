"""Guided calibration (feature 3): test plates, G-code changes, formulas, tuning and the API."""

import asyncio
import hashlib
import json
import math
import re
import struct
import time
import zipfile
from pathlib import Path

import pytest

from app import calibration, config, db, tuning
from app.engine import calib, gcode, slicer
from app.printers.base import Adapter, empty_state
from app.printers.manager import manager

APP_RES = Path("/Applications/Snapmaker Orca.app/Contents/Resources")
needs_orca = pytest.mark.skipif(
    not (APP_RES / "profiles").is_dir() or not (APP_RES / "calib").is_dir(),
    reason="Orca-Profile/Kalibriermodelle fehlen",
)

# --- G-code fixtures per flavor ----------------------------------------------------------------

KLIPPER = """; HEADER_BLOCK_START
; HEADER_BLOCK_END
PRINT_START
SET_PRESSURE_ADVANCE ADVANCE=0.04 ; from the filament profile
;LAYER_CHANGE
;Z:0.25
;HEIGHT:0.25
G1 X10 Y10 E1
;LAYER_CHANGE
;Z:0.45
G1 X11 E1
;LAYER_CHANGE
;Z:1.05
G1 X12 E1
;LAYER_CHANGE
;Z:2.05
G1 X13 E1
;LAYER_CHANGE
;Z:9.05
G1 X14 E1
"""
BAMBU = """; HEADER_BLOCK_START
; HEADER_BLOCK_END
M900 K0.02 L1000 M10
; CHANGE_LAYER
; Z_HEIGHT: 0.2
; LAYER_HEIGHT: 0.2
G1 X1 E1
; CHANGE_LAYER
; Z_HEIGHT: 1
; LAYER_HEIGHT: 0.2
G1 X2 E1
"""
PRUSA = ";LAYER_CHANGE\r\n;Z:0.2\r\nG1 X1 E1\r\n;LAYER_CHANGE\r\n;Z:1.2\r\nG1 X2 E1\r\n"


def _cmds(text: str) -> list[str]:
    return [ln.split(" ;")[0] for ln in text.splitlines() if "Plateful calibration" in ln]


def test_pa_commands_per_flavor():
    p = {"start": 0.0, "end": 0.1, "step": 0.002}
    out, n = calib.insert(KLIPPER.encode(), "pa", p, "klipper")
    text = out.decode()
    assert (
        _cmds(text)
        == [
            "SET_PRESSURE_ADVANCE ADVANCE=0",
            "SET_PRESSURE_ADVANCE ADVANCE=0.002",
            "SET_PRESSURE_ADVANCE ADVANCE=0.004",
            "SET_PRESSURE_ADVANCE ADVANCE=0.018",
        ]
        and n == 4
    )
    # after the profile's own command (which only counts before the first layer) and right after the height
    assert text.index("ADVANCE=0.04") < text.index("ADVANCE=0 ;")
    assert ";Z:0.25\nSET_PRESSURE_ADVANCE ADVANCE=0 ;" in text
    out, _ = calib.insert(BAMBU.encode(), "pa", p, "bambu")
    assert _cmds(out.decode()) == ["M900 K0 L1000 M10", "M900 K0.002 L1000 M10"]
    out, _ = calib.insert(PRUSA.encode(), "pa", p, "prusa")
    assert _cmds(out.decode()) == ["M572 S0", "M572 S0.002"] and b"\r\nM572 S0 ;" in out
    out, _ = calib.insert(PRUSA.encode(), "pa", p, "marlin")
    assert _cmds(out.decode()) == ["M900 K0", "M900 K0.002"]
    assert calib.insert(KLIPPER.encode(), "flow", p, "klipper") == (KLIPPER.encode(), 0)


def test_pa_top_layer_stays_in_last_band():
    p = {"start": 0.0, "end": 0.004, "step": 0.002}  # 3 mm tower
    assert calib.pa_height(p) == 3
    out, _ = calib.insert(KLIPPER.encode(), "pa", p, "klipper")
    assert _cmds(out.decode())[-1] == "SET_PRESSURE_ADVANCE ADVANCE=0.004"


def test_temp_commands():
    p = {"start": 230, "end": 190}
    g = "".join(f";LAYER_CHANGE\n;Z:{z}\nG1 X1 E1\n" for z in (0.25, 9.85, 10.05, 25.0, 89.8, 90.05))
    out, n = calib.insert(g.encode(), "temp", p, "klipper")
    assert _cmds(out.decode()) == ["M104 S230", "M104 S225", "M104 S220", "M104 S190"] and n == 4


def test_postprocess_gcode_3mf_md5(tmp_path):
    data = BAMBU.encode()
    with zipfile.ZipFile(tmp_path / "print.gcode.3mf", "w") as z:
        z.writestr("Metadata/plate_1.gcode", data)
        z.writestr("Metadata/plate_1.gcode.md5", hashlib.md5(data).hexdigest().upper())
        z.writestr("Metadata/plate_1.png", b"png")
    (tmp_path / "plate_1.gcode").write_bytes(data)
    n = calib.postprocess(tmp_path, "print.gcode.3mf", "temp", {"start": 230, "end": 190}, "bambu")
    assert n == 1
    with zipfile.ZipFile(tmp_path / "print.gcode.3mf") as z:
        new = z.read("Metadata/plate_1.gcode")
        assert b"M104 S230 ;" in new
        assert z.read("Metadata/plate_1.gcode.md5").decode() == hashlib.md5(new).hexdigest().upper()
        assert z.read("Metadata/plate_1.png") == b"png"
    assert b"M104 S230" in (tmp_path / "plate_1.gcode").read_bytes()
    (tmp_path / "print.gcode").write_text(KLIPPER)
    assert calib.postprocess(tmp_path, "print.gcode", "pa", {"start": 0, "end": 0.1, "step": 0.002}, "klipper") == 4


# --- Formulas and parameters ---------------------------------------------------------------------


def test_flow_offset_and_results():
    assert calib.flow_offset("flowrate_m0.015") == -0.015
    assert calib.flow_offset("flowrate_0.05") == 0.05
    assert calib.flow_offset("other") is None
    layout = {
        "fields": [{"n": 1, "offset": -0.02}, {"n": 2, "offset": 0.03}],
        "bands": [{"n": 1, "value": 0.0}, {"n": 2, "value": 0.002}],
    }
    assert calib.result("flow", layout, 1, {"filament_flow_ratio": 0.98}) == {
        "value": 0.96,
        "values": {"filament_flow_ratio": 0.96},
    }
    assert calib.result("pa", layout, 2, {})["values"] == {"enable_pressure_advance": True, "pressure_advance": 0.002}
    temp = {"bands": [{"n": 1, "value": 230}, {"n": 2, "value": 225}]}
    assert calib.result("temp", temp, 2, {})["values"] == {
        "nozzle_temperature": 225,
        "nozzle_temperature_initial_layer": 230,
    }
    with pytest.raises(calib.CalibError):
        calib.result("flow", layout, 7, {})


def test_params():
    assert calib.default_params("temp", "PLA") == {"start": 230, "end": 190}
    assert calib.default_params("temp", "PETG-CF") == {"start": 260, "end": 230}
    assert calib.default_params("temp", "PC") == {"start": 290, "end": 260}
    assert calib.default_params("pa", "PLA") == {"start": 0.0, "end": 0.1, "step": 0.002}
    assert calib.default_params("pa", "PLA", bowden=True)["step"] == 0.02
    assert calib.clean_params("temp", {"start": 222, "end": 201}, "PLA") == {"start": 220, "end": 200}
    assert calib.clean_params("flow", {"fine": 1}, "PLA") == {"fine": True}
    for kind, bad in (
        ("temp", {"start": 200, "end": 220}),
        ("temp", {"start": 400}),
        ("pa", {"step": 0}),
        ("pa", {"end": 1.0}),
        ("pa", {"start": "x"}),
    ):
        with pytest.raises(calib.CalibError):
            calib.clean_params(kind, bad, "PLA")
    assert calib.flavor({"protocol": "bambu"}) == "bambu"
    assert calib.flavor({"protocol": "moonraker"}) == "klipper"
    assert calib.flavor({"protocol": "prusalink"}) == "prusa"
    assert calib.flavor({"protocol": "x"}, {"gcode_flavor": "reprapfirmware"}) == "reprap"
    assert calib.flavor({"protocol": "x"}, {"gcode_flavor": "marlin2"}) == "marlin"


# --- Test plates -------------------------------------------------------------------------------------


def _box_stl(path: Path, w: float, d: float, h: float) -> None:
    p = [(x, y, z) for z in (0, h) for y in (0, d) for x in (0, w)]
    faces = [
        (0, 2, 1),
        (1, 2, 3),
        (4, 5, 6),
        (5, 7, 6),
        (0, 1, 4),
        (1, 5, 4),
        (2, 6, 3),
        (3, 6, 7),
        (0, 4, 2),
        (2, 4, 6),
        (1, 3, 5),
        (3, 7, 5),
    ]
    out = b"\0" * 80 + struct.pack("<I", len(faces))
    for f in faces:
        out += struct.pack("<3f", 0, 0, 0)
        for i in f:
            out += struct.pack("<3f", *p[i])
        out += b"\0\0"
    path.write_bytes(out)


@pytest.fixture()
def models(tmp_path, monkeypatch):
    d = tmp_path / "calib"
    (d / "pressure_advance").mkdir(parents=True)
    (d / "temperature_tower").mkdir()
    (d / "filament_flow").mkdir()
    (d / "retraction").mkdir()
    _box_stl(d / "pressure_advance" / "tower_with_seam.stl", 70, 70, 60)
    _box_stl(d / "retraction" / "retraction_tower.stl", 40, 15, 80.4)
    _box_stl(d / "temperature_tower" / "temperature_tower.stl", 44, 10, 370)
    (tmp_path / "handy_models").mkdir()
    _box_stl(tmp_path / "handy_models" / "OrcaToleranceTest.stl", 57.94, 14.4, 6.4)  # the bar's outline
    objs = "".join(
        f'<object id="{i + 1}" name="flowrate_{n}" type="model"><mesh><vertices>'
        + "".join(f'<vertex x="{x + 32 * i}" y="{y}" z="{z}"/>' for z in (0, 2) for y in (0, 30) for x in (0, 30))
        + '</vertices><triangles><triangle v1="0" v2="1" v3="2"/></triangles></mesh></object>'
        for i, n in enumerate(("m0.01", "0", "0.01"))
    )
    items = "".join(f'<item objectid="{i + 1}"/>' for i in range(3))
    with zipfile.ZipFile(d / "filament_flow" / "Orca-LinearFlow.3mf", "w") as z:
        z.writestr("3D/3dmodel.model", f'<model><resources>{objs}</resources><build p:UUID="x">{items}</build></model>')
        z.writestr("Metadata/thumbnail.png", b"png")
    monkeypatch.setattr(calib, "calib_dir", lambda: d)
    return d


def _model(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        return z.read("3D/3dmodel.model").decode()


def test_available(models):
    assert all(calib.available(k) for k in calib.KINDS)
    (models / "pressure_advance" / "tower_with_seam.stl").unlink()
    assert not calib.available("pa")


def test_build_pa_scales_to_the_range(models, tmp_path):
    lay = calib.build(
        "pa",
        tmp_path / "pa.3mf",
        {"printable_area": ["0x0", "270x0", "270x270", "0x270"]},
        {"start": 0, "end": 0.05, "step": 0.002},
    )
    assert lay["height"] == 26 and len(lay["bands"]) == 26
    assert lay["bands"][0] == {"n": 1, "z0": 0, "z1": 1, "value": 0} and lay["bands"][-1]["value"] == 0.05
    item = re.search(r'transform="([^"]+)"', _model(tmp_path / "pa.3mf"))[1].split()
    assert float(item[8]) == pytest.approx(26 / 60) and float(item[9]) == pytest.approx(100)  # 135 − 35


def test_build_temp_cuts_the_blocks(models, tmp_path):
    lay = calib.build(
        "temp", tmp_path / "t.3mf", {"printable_area": ["0x0", "256x0", "256x256", "0x256"]}, {"start": 230, "end": 190}
    )
    assert [b["value"] for b in lay["bands"]] == [230, 225, 220, 215, 210, 205, 200, 195, 190]
    model = _model(tmp_path / "t.3mf")
    zs = [float(z) for z in re.findall(r'<vertex [^>]*z="([^"]+)"', model)]
    assert min(zs) == pytest.approx(240) and max(zs) == pytest.approx(330)  # blocks 24 … 32
    assert re.search(r'transform="([^"]+)"', model)[1].split()[-1] == "-240.0000"


def test_build_flow_layout(models, tmp_path):
    lay = calib.build(
        "flow", tmp_path / "f.3mf", {"printable_area": ["0x0", "256x0", "256x256", "0x256"]}, {"fine": False}
    )
    assert [f["offset"] for f in lay["fields"]] == [-0.01, 0.0, 0.01]  # one row: left to right
    assert lay["fields"][0]["box"][0] == pytest.approx(128 - 47)
    model = _model(tmp_path / "f.3mf")
    assert model.count("<item ") == 3 and 'transform="1 0 0 0 1 0 0 0 1 ' in model
    with zipfile.ZipFile(tmp_path / "f.3mf") as z:
        assert z.read("Metadata/thumbnail.png") == b"png"
    calib.flow_ratios(tmp_path / "f.3mf", 0.98)
    with zipfile.ZipFile(tmp_path / "f.3mf") as z:
        cfg = z.read("Metadata/model_settings.config").decode()
    assert '<object id="1">' in cfg and 'value="0.989796"' in cfg and 'value="1.010204"' in cfg


def test_cut_mesh_keeps_it_closed():
    verts = [(x, y, z) for z in (0, 100) for y in (0, 10) for x in (0, 10)]
    tris = [
        (0, 2, 1),
        (1, 2, 3),
        (4, 5, 6),
        (5, 7, 6),
        (0, 1, 4),
        (1, 5, 4),
        (2, 6, 3),
        (3, 6, 7),
        (0, 4, 2),
        (2, 4, 6),
        (1, 3, 5),
        (3, 7, 5),
    ]
    mesh = (
        "<mesh><vertices>"
        + "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in verts)
        + "</vertices><triangles>"
        + "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in tris)
        + "</triangles></mesh>"
    )
    out = calib.cut_mesh(mesh, 20, 50)
    zs = [float(z) for z in re.findall(r'z="([^"]+)"', out)]
    assert min(zs) == pytest.approx(20) and max(zs) == pytest.approx(50)
    edges = {}
    for a, b, c in re.findall(r'v1="(\d+)" v2="(\d+)" v3="(\d+)"', out):
        for e in ((a, b), (b, c), (c, a)):
            edges[e] = edges.get(e, 0) + 1
    assert all(edges.get((b, a)) == n for (a, b), n in edges.items())  # every edge has its partner


def test_apply_overrides(tmp_path, models):
    machine = {"nozzle_diameter": ["0.4"]}
    fil = {
        "filament_flow_ratio": ["0.98"],
        "filament_max_volumetric_speed": ["21"],
        "pressure_advance": ["0.04"],
        "enable_pressure_advance": ["1"],
        "nozzle_temperature": ["220"],
    }
    process = {
        "outer_wall_speed": ["200", "200"],
        "line_width": "0.42",
        "layer_height": "0.2",
        "top_surface_speed": "250",
        "internal_solid_infill_speed": "300",
    }
    f = json.loads(json.dumps(fil))
    pr = json.loads(json.dumps(process))
    calib.apply({"kind": "pa", "params": {}}, tmp_path / "x.3mf", pr, [f], machine)
    assert f["enable_pressure_advance"] == ["0"] and f["slow_down_layer_time"] == "1"
    assert pr["seam_position"] == "back" and pr["wall_loops"] == "2" and pr["brim_type"] == "brim_ears"
    assert pr["outer_wall_speed"] == ["200", "200"]  # 21 mm³/s are 260 mm/s here
    f["filament_max_volumetric_speed"] = ["5"]
    calib.apply({"kind": "pa", "params": {}}, tmp_path / "x.3mf", pr, [f], machine)
    assert pr["outer_wall_speed"] == ["66", "66"]  # the filament's limit wins (as Orca)
    f = json.loads(json.dumps(fil))
    calib.apply({"kind": "temp", "params": {"start": 240}}, tmp_path / "x.3mf", pr, [f], machine)
    assert f["nozzle_temperature"] == ["240"] and f["nozzle_temperature_initial_layer"] == "240"
    calib.build("flow", tmp_path / "f.3mf", {"printable_area": ["0x0", "256x256"]}, {})
    pr = json.loads(json.dumps(process))
    calib.apply({"kind": "flow", "params": {}}, tmp_path / "f.3mf", pr, [json.loads(json.dumps(fil))], machine)
    assert pr["wall_loops"] == "1" and pr["top_surface_pattern"] == "archimedeanchords"
    assert pr["layer_height"] == "0.2" and pr["top_surface_line_width"] == "0.48"
    assert int(pr["top_surface_speed"]) < 250
    with zipfile.ZipFile(tmp_path / "f.3mf") as z:
        assert "print_flow_ratio" in z.read("Metadata/model_settings.config").decode()


# --- API, tuning ----------------------------------------------------------------------------------------

TOOLS = [
    {"index": 0, "label": "1", "type": "PLA", "color": "#FFFFFF", "empty": False},
    {"index": 1, "label": "2", "type": "PETG", "color": "#00FF00", "empty": False},
    {"index": 2, "label": "3", "type": None, "color": None, "empty": True},
]


class FakeU1(Adapter):
    protocol = "moonraker"

    def __init__(self, row):
        super().__init__(row, self._noop)
        self.sent = []
        self.reported_tools = [dict(t) for t in TOOLS]
        self.state = {**empty_state(), "status": "idle", "tools": [dict(t) for t in TOOLS]}

    async def _noop(self, pid):
        return None

    async def set_filament(self, index, entry, info):
        self.sent.append(index)


@pytest.fixture()
def u1(client, admin, monkeypatch):
    from app import push

    monkeypatch.setattr(push, "public_key", lambda: None)  # no Web Push here, only the notice
    monkeypatch.setattr(config, "ORCA_PROFILES", str(APP_RES / "profiles"))
    monkeypatch.setattr("app.engine.library._library", None)
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('U1', 'snapmaker_u1', 'moonraker', 'x')"
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    row = {"id": pid, "name": "U1", "model": "snapmaker_u1", "protocol": "moonraker", "host": "x", "settings": {}}
    manager.rows[pid] = row
    manager.adapters[pid] = FakeU1(row)
    yield pid
    manager.adapters.clear()
    manager.rows.clear()


def _slots(pid):
    conn = db.connect()
    try:
        return (
            json.loads(conn.execute("SELECT settings FROM printers WHERE id = ?", (pid,)).fetchone()[0]).get("slots")
            or {}
        )
    finally:
        conn.close()


def _finish_print(cid, status="done"):
    """A slice and a job for the test plate, the job ended as status."""
    conn = db.connect()
    try:
        c = conn.execute("SELECT * FROM calibrations WHERE id = ?", (cid,)).fetchone()
        sid = (
            c["slice_id"]
            or conn.execute(
                "INSERT INTO slices(file_id, user_id, printer_id, model, status) "
                "VALUES (?, 1, ?, 'snapmaker_u1', 'done')",
                (c["file_id"], c["printer_id"]),
            ).lastrowid
        )
        conn.execute("UPDATE calibrations SET slice_id = ? WHERE id = ?", (sid, cid))
        conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status) VALUES (?, ?, 1, 'k', ?)",
            (sid, c["printer_id"], status),
        )
        conn.commit()
        return c["printer_id"]
    finally:
        conn.close()


@needs_orca
def test_tests_for_a_slot(client, u1):
    r = client.get("/api/calibrations/tests", params={"printer_id": u1, "tool": 1})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["material"] == "PETG" and d["tool"]["label"] == "T2" and d["printer"]["flavor"] == "klipper"
    assert [t["kind"] for t in d["tests"]] == [
        "temp",
        "flow",
        "pa",
        "retract",
        "retract_speed",
        "mvs",
        "overhang",
        "fit",
        "shrink",
    ]
    assert all(t["available"] for t in d["tests"])
    assert d["tests"][0]["params"] == {"start": 260, "end": 230}
    assert "filament_flow_ratio" in d["values"] and d["profile"]["name"]
    # retraction: the printer's value where the filament profile has none; speed only up to the printer's E speed
    assert d["values"]["filament_retraction_length"] is not None and d["values"]["filament_retraction_speed"]
    tests = {t["kind"]: t for t in d["tests"]}
    assert tests["retract"]["params"] == {"start": 0.0, "end": 2.0, "step": 0.1}
    assert tests["retract_speed"]["params"]["end"] <= 30 and tests["mvs"]["params"]["start"] == 6
    assert d["limits"]["mvs_max"] == 30
    assert client.get("/api/calibrations/tests", params={"printer_id": u1, "tool": 7}).status_code == 404


@needs_orca
def test_flow_from_start_to_profile(client, u1):
    r = client.post("/api/calibrations", json={"printer_id": u1, "tool": 1, "kind": "flow"})
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["status"] == "prepared" and len(c["layout"]["fields"]) == 11
    # the plate stays out of the library, but it is a file of its own
    assert client.get("/api/files").json()["files"] == []
    assert client.get(f"/api/files/{c['file_id']}").status_code == 200
    assert (
        client.post("/api/calibrations", json={"printer_id": u1, "tool": 2, "kind": "flow"}).json()["detail"]["code"]
        == "slot_empty"
    )
    # printed → evaluate
    pid = _finish_print(c["id"])
    asyncio.run(calibration.on_printer_change(pid, {"status": "printing"}, {"status": "finished"}))
    assert client.get(f"/api/calibrations/{c['id']}").json()["status"] == "printed"
    notes = client.get("/api/push/notices", params={"after": 0}).json()["notices"]
    assert [n["url"] for n in notes] == [f"#/more/calibrate/{c['id']}"]
    field = next(f for f in c["layout"]["fields"] if f["offset"] == -0.02)
    r = client.post(f"/api/calibrations/{c['id']}/choice", json={"choice": field["n"]})
    assert r.status_code == 200, r.text
    old = c["base"]["values"]["filament_flow_ratio"]
    assert r.json()["value"] == pytest.approx(round(old - 0.02, 3))
    r = client.post(f"/api/calibrations/{c['id']}/apply", json={"suffix": "kalibriert"})
    assert r.status_code == 200, r.text
    a = r.json()["applied"]
    assert a["created"] and a["name"].endswith("· kalibriert (U1 T2)")
    assert a["old"]["filament_flow_ratio"] == old and a["new"]["filament_flow_ratio"] == pytest.approx(old - 0.02)
    # the slot points to the profile, nothing went to the printer
    entry = _slots(u1)["1"]
    assert entry["profile"]["id"] == a["profile_id"] and entry["type"] == "PETG"
    assert manager.adapters[u1].sent == []
    prof = client.get(f"/api/profiles/{a['profile_id']}").json()
    assert prof["inherits"] == c["base"]["name"]
    # closed: no second apply, the plate file is gone
    assert client.post(f"/api/calibrations/{c['id']}/apply", json={}).status_code == 409
    assert client.get(f"/api/files/{c['file_id']}").status_code == 404

    # next test of the same slot: the same profile is updated
    c2 = client.post("/api/calibrations", json={"printer_id": u1, "tool": 1, "kind": "temp"}).json()
    assert c2["base"]["name"] == a["name"]
    assert client.post(f"/api/calibrations/{c2['id']}/apply", json={}).json()["detail"]["code"] == "choice_missing"
    _finish_print(c2["id"])
    client.post(f"/api/calibrations/{c2['id']}/choice", json={"choice": 3})
    a2 = client.post(f"/api/calibrations/{c2['id']}/apply", json={}).json()["applied"]
    assert a2["profile_id"] == a["profile_id"] and not a2["created"]
    assert a2["new"] == {"nozzle_temperature": 250, "nozzle_temperature_initial_layer": 255}
    data = client.get(f"/api/profiles/{a['profile_id']}").json()["set"]
    assert data["filament_flow_ratio"] == pytest.approx(old - 0.02) and data["nozzle_temperature"] == 250


@needs_orca
def test_discard_and_reprint(client, u1):
    c = client.post("/api/calibrations", json={"printer_id": u1, "tool": 0, "kind": "pa"}).json()
    assert c["layout"]["height"] == 51 and c["layout"]["bands"][10]["value"] == 0.02
    _finish_print(c["id"], "failed")
    assert client.get(f"/api/calibrations/{c['id']}").json()["status"] == "sliced"  # can print again
    r = client.post(f"/api/calibrations/{c['id']}/discard")
    assert r.json()["status"] == "discarded"
    assert client.post(f"/api/calibrations/{c['id']}/choice", json={"choice": 1}).status_code == 409
    assert _slots(u1) == {}
    assert [x["id"] for x in client.get("/api/calibrations").json()["calibrations"]] == [c["id"]]


@needs_orca
def test_slicing_hook(client, u1, monkeypatch):
    """create_slice takes the test and the slot from the calibration, _run_slice puts the commands in."""
    seen = {}

    async def fake_run(job, on_state=None, runner=None):
        seen["job"] = job
        job.workdir.mkdir(parents=True, exist_ok=True)
        (job.workdir / "print.gcode").write_text(KLIPPER)
        return {"output": "print.gcode", "seconds": 60}

    monkeypatch.setattr(slicer, "run", fake_run)
    c = client.post("/api/calibrations", json={"printer_id": u1, "tool": 1, "kind": "pa"}).json()
    r = client.post(
        "/api/slices",
        json={
            "file_id": c["file_id"],
            "printer_id": u1,
            "mapping": [0],
            "edit": [{"src": 0, "m": [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]}],
        },
    )
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    assert r.json()["params"]["calibration"] == c["id"] and r.json()["params"]["mapping"] == [1]
    for _ in range(100):
        s = client.get(f"/api/slices/{sid}").json()
        if s["status"] == "done":
            break
        time.sleep(0.05)
    assert s["status"] == "done" and s["result"]["calibration"] == {"kind": "pa", "commands": 4}
    assert seen["job"].calib["kind"] == "pa" and seen["job"].edit is None
    assert "SET_PRESSURE_ADVANCE ADVANCE=0.002" in (config.SLICES_DIR / str(sid) / "print.gcode").read_text()
    assert client.get(f"/api/calibrations/{c['id']}").json()["status"] == "sliced"
    # another printer can't slice the plate
    conn = db.connect()
    try:
        other = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('B', 'bambu_p1s', 'bambu', 'y')"
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    r = client.post("/api/slices", json={"file_id": c["file_id"], "printer_id": other})
    assert r.json()["detail"]["code"] == "calibration_printer"


def test_slot_label_and_short_name():
    assert tuning.slot_label({"index": 1, "label": "2"}) == "T2"
    assert tuning.slot_label({"index": 254, "label": "ext"}) == "Ext"
    assert tuning.slot_label({"index": 5, "label": "B2"}) == "B2"
    assert tuning.short_name("Snapmaker PLA Basic @U1") == "Snapmaker PLA Basic"
    assert gcode  # imported for the 3MF helpers


# --- K1: retraction and max volumetric speed ---------------------------------------------------------

# as Orca writes it with the marker length: a retraction before each travel, back again after it
RETRACT_G = """; HEADER_BLOCK_START
; HEADER_BLOCK_END
G1 E-0.8 F1800 ; start G-code, not the test's
;LAYER_CHANGE
;Z:0.2
G1 X1 Y1 E.5
G1 E-1.234 F1800
G1 X30 Y1 F30000
G1 E1.234 F1800
;LAYER_CHANGE
;Z:1.4
G1 E-1.234 F1800
G1 E1.234 F1800
;LAYER_CHANGE
;Z:1.6
G1 E-1.234 F1800
G1 E1.234 F1800
;LAYER_CHANGE
;Z:3.6
G1 E-1.234 F1800
G1 E1.234
;LAYER_CHANGE
;Z:30
G1 E-1.234 F1800
G1 E-0.8 F1800
"""
RETRACT_BAMBU = """M83
; CHANGE_LAYER
; Z_HEIGHT: 0.2
G1 E-1.234 F1800
G1 E1.234 F1800
; CHANGE_LAYER
; Z_HEIGHT: 2.6
G1 E-1.234 F1800
G1 E1.234 F1800
"""


def _moves(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if re.match(r"G1 E-?[\d.]+( F\d+)?$", ln)]


def test_retraction_length_per_height():
    p = {"start": 0.0, "end": 2.0, "step": 0.1}
    out, n = calib.insert(RETRACT_G.encode(), "retract", p, "klipper")
    text = out.decode()
    # base and first band (up to 1.4 mm) 0 mm, then one step per mm; the top stays at the end of the range
    assert _moves(text) == [
        "G1 E0 F1800",
        "G1 E0 F1800",
        "G1 E0 F1800",
        "G1 E0 F1800",
        "G1 E-0.1 F1800",
        "G1 E0.1 F1800",
        "G1 E-0.3 F1800",
        "G1 E0.3",
        "G1 E-2 F1800",
        "G1 E-0.8 F1800",
    ]
    assert "G1 E-0.8 F1800 ; start G-code" in text and "1.234" not in text
    assert [ln for ln in text.splitlines() if "Plateful calibration" in ln] == [
        "; Plateful calibration: retraction length 0.0 mm",
        "; Plateful calibration: retraction length 0.1 mm",
        "; Plateful calibration: retraction length 0.3 mm",
        "; Plateful calibration: retraction length 2.0 mm",
    ]
    assert n == 4
    out, _ = calib.insert(RETRACT_BAMBU.encode(), "retract", {"start": 1.0, "end": 6.0, "step": 0.2}, "bambu")
    assert _moves(out.decode()) == ["G1 E-1 F1800", "G1 E1 F1800", "G1 E-1.4 F1800", "G1 E1.4 F1800"]


def test_retraction_speed_per_height():
    p = {"start": 10, "end": 30, "step": 2, "length": 0.8}
    out, n = calib.insert(RETRACT_G.encode(), "retract_speed", p, "klipper")
    moves = _moves(out.decode())
    assert moves[:2] == ["G1 E-0.8 F600", "G1 E0.8 F600"] and moves[4:6] == ["G1 E-0.8 F720", "G1 E0.8 F720"]
    assert moves[6:9] == ["G1 E-0.8 F960", "G1 E0.8 F960", "G1 E-0.8 F1800"] and n == 4


MVS_G = """;LAYER_CHANGE
;Z:0.32
G1 F1200
G1 X1 Y1 E.5
G1 X2 Y2 E.5 F1800
;LAYER_CHANGE
;Z:0.64
G1 Z.64 F30000
G1 F3000
G1 Z.65 X5 Y5 E.1
G1 X6 Y6 E.1 F3000
G1 E-.8 F1800
;LAYER_CHANGE
;Z:1.6
G1 F3000
G1 X7 Y7 F30000
"""


def test_mvs_speed_per_layer():
    p = {"start": 10.0, "end": 30.0, "step": 0.5, "lh": 0.32, "lw": 0.7, "flow": 1.0}
    out, n = calib.insert(MVS_G.encode(), "mvs", p, "klipper")
    text = out.decode().splitlines()
    f10, f105 = round(calib.mvs_feedrate(p, 10)), round(calib.mvs_feedrate(p, 10.5))
    assert f10 == 2970  # 10 mm³/s ÷ (0.32 × (0.7 − 0.32 × (1 − π/4))) mm² = 49.5 mm/s
    # first layer keeps Orca's speeds, then every wall speed is the height's; travel and retraction stay
    assert text[3:6] == ["G1 F1200", "G1 X1 Y1 E.5", "G1 X2 Y2 E.5 F1800"]
    assert "G1 Z.64 F30000" in text and f"G1 F{f10}" in text and f"G1 X6 Y6 E.1 F{f10}" in text
    assert "G1 E-.8 F1800" in text and f"G1 F{f105}" in text and "G1 X7 Y7 F30000" in text
    assert n == 2
    # flow ratio: more filament per mm, so slower for the same mm³/s
    assert calib.mvs_feedrate({**p, "flow": 0.98}, 10) > calib.mvs_feedrate(p, 10)


def test_k1_values_at_height_and_results():
    p = {"start": 0.0, "end": 2.0, "step": 0.1}
    assert [calib.value_at("retract", p, z) for z in (0.2, 0.4, 1.4, 1.41, 2.4, 21.4, 30)] == [
        0,
        0,
        0,
        0.1,
        0.1,
        2.0,
        2.0,
    ]
    m = {"start": 10.0, "end": 12.0, "step": 0.5}
    assert [calib.value_at("mvs", m, z) for z in (0.32, 1.0, 1.28, 4.8, 99)] == [10, 10, 10.5, 12, 12]
    bands = {"bands": [{"n": 1, "value": 0.4}, {"n": 2, "value": 22.0}, {"n": 3, "value": 35}]}
    assert calib.result("retract", bands, 1, {}) == {"value": 0.4, "values": {"filament_retraction_length": 0.4}}
    assert calib.result("mvs", bands, 2, {}) == {"value": 18.5, "values": {"filament_max_volumetric_speed": 18.5}}
    assert calib.result("retract_speed", bands, 3, {})["values"] == {"filament_retraction_speed": 35}
    with pytest.raises(calib.CalibError):
        calib.result("mvs", bands, 9, {})


def test_k1_params_and_limits():
    assert calib.default_params("retract", "PLA") == {"start": 0.0, "end": 2.0, "step": 0.1}
    assert calib.default_params("retract", "PLA", bowden=True) == {"start": 1.0, "end": 6.0, "step": 0.2}
    assert calib.default_params("retract_speed", "PLA", ctx={"max_e": 30}) == {"start": 10, "end": 30, "step": 2}
    assert calib.default_params("retract_speed", "PLA")["end"] == 40
    assert calib.default_params("mvs", "PLA") == {"start": 10, "end": 30, "step": 0.5}
    assert calib.default_params("mvs", "PETG") == {"start": 6, "end": 22, "step": 0.5}
    assert calib.default_params("mvs", "PLA", ctx={"nozzle": 0.6}) == {"start": 22.5, "end": 67.5, "step": 0.5}
    assert calib.mvs_range("TPU") == (2, 10, 15)
    assert calib.clean_params("retract", {"start": 0.2, "end": 1.0, "step": 0.05}, "PLA") == {
        "start": 0.2,
        "end": 1.0,
        "step": 0.05,
    }
    assert calib.retract_height({"start": 0.0, "end": 2.0, "step": 0.1}) == pytest.approx(21.4)  # as Orca
    for kind, bad, ctx in (
        ("retract", {"end": 5}, None),
        ("retract", {"step": 0.01}, None),
        ("retract_speed", {"end": 60}, {"max_e": 30}),
        ("mvs", {"end": 41}, None),
        ("mvs", {"end": 30, "step": 0.2}, None),
        ("mvs", {"start": "x"}, None),
    ):
        with pytest.raises(calib.CalibError):
            calib.clean_params(kind, bad, "PLA", ctx=ctx)
    assert calib.clean_params("retract", {"end": 5}, "PLA", bowden=True)["end"] == 5
    # the layer and line of the vase, within the printer's limit
    assert calib.mvs_layer({"nozzle_diameter": ["0.4"], "max_layer_height": ["0.28"]}) == (0.28, 0.7)
    assert calib.mvs_layer({"nozzle_diameter": ["0.4"]}) == (0.32, 0.7)
    prep = calib.prepare(
        "retract_speed", {"start": 10}, {"retraction_length": ["1.5"]}, {"filament_retraction_length": ["nil"]}
    )
    assert prep["length"] == 1.5
    assert (
        calib.prepare("retract_speed", {}, {"retraction_length": ["1.5"]}, {"filament_retraction_length": ["0.6"]})[
            "length"
        ]
        == 0.6
    )
    assert calib.prepare("mvs", {}, {"nozzle_diameter": ["0.4"]}, {"filament_flow_ratio": ["0.95"]}) == {
        "lh": 0.32,
        "lw": 0.7,
        "flow": 0.95,
    }


def test_build_retract_and_mvs(models, tmp_path):
    bed = {"printable_area": ["0x0", "256x0", "256x256", "0x256"]}
    lay = calib.build("retract", tmp_path / "r.3mf", bed, {"start": 0.0, "end": 2.0, "step": 0.1})
    assert lay["height"] == 21.4 and len(lay["bands"]) == 21
    assert lay["bands"][0] == {"n": 1, "z0": 0.4, "z1": 1.4, "value": 0.0} and lay["bands"][-1]["value"] == 2.0
    zs = [float(z) for z in re.findall(r'<vertex [^>]*z="([^"]+)"', _model(tmp_path / "r.3mf"))]
    assert min(zs) == pytest.approx(0) and max(zs) == pytest.approx(21.4)
    lay = calib.build("retract_speed", tmp_path / "s.3mf", bed, {"start": 10, "end": 30, "step": 2, "length": 0.8})
    assert [b["value"] for b in lay["bands"]][:3] == [10, 12, 14] and lay["height"] == 11.4
    lay = calib.build("mvs", tmp_path / "m.3mf", bed, {"start": 10.0, "end": 12.0, "step": 0.5})
    assert lay["height"] == 5 and [b["value"] for b in lay["bands"]] == [10, 10.5, 11, 11.5, 12]
    model = _model(tmp_path / "m.3mf")
    assert 'transform="1 0 0 0 1 0 0 0 1 128.0000 128.0000 0"' in model
    edges = {}
    for a, b, c in re.findall(r'v1="(\d+)" v2="(\d+)" v3="(\d+)"', model):
        for e in ((a, b), (b, c), (c, a)):
            edges[e] = edges.get(e, 0) + 1
    assert all(edges.get((b, a)) == n == 1 for (a, b), n in edges.items())  # closed, every edge once each way


def test_apply_k1_overrides(tmp_path):
    machine = {"nozzle_diameter": ["0.4"], "max_layer_height": ["0.28"]}
    fil = {"filament_retraction_length": ["nil"], "filament_wipe": ["nil"], "filament_max_volumetric_speed": ["21"]}
    f, pr = json.loads(json.dumps(fil)), {"layer_height": "0.2"}
    calib.apply({"kind": "retract", "params": {}}, tmp_path / "x.3mf", pr, [f], machine)
    assert f["filament_retraction_length"] == ["1.234"] and f["filament_wipe"] == ["0"]
    assert f["filament_retract_restart_extra"] == "0" and pr["wall_loops"] == "2" and pr["layer_height"] == "0.2"
    f, pr = json.loads(json.dumps(fil)), {}
    calib.apply({"kind": "mvs", "params": {"lh": 0.28, "lw": 0.7}}, tmp_path / "x.3mf", pr, [f], machine)
    assert pr["spiral_mode"] == "1" and pr["layer_height"] == "0.28" and pr["outer_wall_line_width"] == "0.7"
    assert pr["bottom_shell_layers"] == "1" and f["filament_max_volumetric_speed"] == ["200"]


@pytest.fixture()
def no_spoolman(client, monkeypatch):
    """Spoolman configured, every write recorded (a calibration must never write there)."""
    from app import spools

    writes = []

    async def req(sm, method, path, **kw):
        if method.upper() != "GET":
            writes.append((method, path))
        return []

    monkeypatch.setattr(spools.Spoolman, "_req", req)
    return writes


@needs_orca
@pytest.mark.parametrize(
    "kind,choice,key",
    [
        ("retract", 4, "filament_retraction_length"),
        ("retract_speed", 2, "filament_retraction_speed"),
        ("mvs", 21, "filament_max_volumetric_speed"),
    ],
)
def test_k1_from_start_to_profile(client, u1, no_spoolman, kind, choice, key):
    r = client.post("/api/calibrations", json={"printer_id": u1, "tool": 0, "kind": kind})
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["status"] == "prepared" and c["layout"]["bands"]
    if kind == "mvs":
        assert c["params"]["lh"] == 0.32 and c["params"]["lw"] == 0.7  # kept for the G-code
    if kind == "retract_speed":
        assert c["params"]["length"] == c["base"]["values"]["filament_retraction_length"]
    assert (
        client.post(
            "/api/calibrations", json={"printer_id": u1, "tool": 0, "kind": "mvs", "params": {"end": 99}}
        ).json()["detail"]["code"]
        == "calib_range"
    )
    _finish_print(c["id"])
    r = client.post(f"/api/calibrations/{c['id']}/choice", json={"choice": choice})
    assert r.status_code == 200, r.text
    expected = calib.result(kind, c["layout"], choice, {})["value"]
    assert r.json()["value"] == expected
    a = client.post(f"/api/calibrations/{c['id']}/apply", json={"suffix": "kalibriert"}).json()["applied"]
    assert a["new"] == {key: expected} and a["old"][key] == c["base"]["values"][key]
    assert client.get(f"/api/profiles/{a['profile_id']}").json()["set"][key] == expected
    # only in Plateful: nothing to the printer, nothing to Spoolman
    assert manager.adapters[u1].sent == [] and no_spoolman == []


# --- K2: fit and shrinkage ---------------------------------------------------------------------------


def test_k2_build_fit_and_shrink(models, tmp_path):
    bed = {"printable_area": ["0x0", "256x0", "256x256", "0x256"]}
    lay = calib.build("fit", tmp_path / "fit.3mf", bed, {})
    assert [h["clearance"] for h in lay["holes"]] == [0.0, 0.05, 0.1, 0.2, 0.3, 0.4] and lay["pin"] == 6
    assert lay["bar"] == [57.94, 14.4] and lay["holes"][0]["af"] == 6.0
    assert re.search(r'transform="([^"]+)"', _model(tmp_path / "fit.3mf"))[1].split()[9:11] == ["99.0300", "120.8000"]
    # another model than the one the holes were measured on
    _box_stl(tmp_path / "handy_models" / "OrcaToleranceTest.stl", 40, 14.4, 6)
    with pytest.raises(calib.CalibError):
        calib.build("fit", tmp_path / "fit2.3mf", bed, {})
    (tmp_path / "handy_models" / "OrcaToleranceTest.stl").unlink()
    assert not calib.available("fit") and calib.available("shrink")

    lay = calib.build("shrink", tmp_path / "s.3mf", bed, {"xy": 100, "z": 100})
    assert lay["measure"] == {"x": 100.0, "y": 100.0, "z": 10.0}
    model = _model(tmp_path / "s.3mf")
    vs = [
        (float(x), float(y), float(z)) for x, y, z in re.findall(r'<vertex x="([^"]+)" y="([^"]+)" z="([^"]+)"', model)
    ]
    assert max(v[0] for v in vs) - min(v[0] for v in vs) == pytest.approx(100)
    assert max(v[1] for v in vs) - min(v[1] for v in vs) == pytest.approx(100)
    assert max(v[2] for v in vs) == pytest.approx(10)
    edges = {}
    for a, b, c in re.findall(r'v1="(\d+)" v2="(\d+)" v3="(\d+)"', model):
        for e in ((a, b), (b, c), (c, a)):
            edges[e] = edges.get(e, 0) + 1
    assert all(edges.get((b, a)) == n == 1 for (a, b), n in edges.items())  # closed
    # outward normals: positive volume
    tris = [tuple(int(i) for i in t) for t in re.findall(r'v1="(\d+)" v2="(\d+)" v3="(\d+)"', model)]
    vol = sum(
        (
            vs[a][0] * (vs[b][1] * vs[c][2] - vs[b][2] * vs[c][1])
            - vs[a][1] * (vs[b][0] * vs[c][2] - vs[b][2] * vs[c][0])
            + vs[a][2] * (vs[b][0] * vs[c][1] - vs[b][1] * vs[c][0])
        )
        / 6
        for a, b, c in tris
    )
    assert vol == pytest.approx((100 * 10 * 2 - 100 - 1.5 * 1.5) * 10, rel=1e-3)


def test_k2_results():
    lay = {"holes": [{"n": i + 1, "clearance": c} for i, c in enumerate((0, 0.05, 0.1, 0.2, 0.3, 0.4))]}
    assert calib.result("fit", lay, 4, {}) == {"value": 0.2, "values": {"xy_hole_compensation": 0.2}}
    with pytest.raises(calib.CalibError):
        calib.result("fit", lay, 7, {})
    with pytest.raises(calib.CalibError):
        calib.result("shrink", {"measure": {"x": 100}}, 1, {})
    lay = {"measure": {"x": 100.0, "y": 100.0, "z": 10.0}}
    # 99.2 mm out of 100: the part shrinks to 99.2 %; profile was at 100 %
    r = calib.measured(lay, {"xy": 100, "z": 100}, {"x": 99.1, "y": 99.3, "z": 9.95})
    assert r == {"value": 99.2, "values": {"filament_shrink": 99.2, "filament_shrinkage_compensation_z": 99.5}}
    # the test already printed with 99.5 %: the rest comes on top
    r = calib.measured(lay, {"xy": 99.5, "z": 100}, {"x": 99.8, "y": 99.8})
    assert r["values"] == {"filament_shrink": 99.3}
    for bad, code in (
        ({"x": 96.9, "y": 100}, "measure_range_x"),
        ({"x": 100, "y": 103.5}, "measure_range_y"),
        ({"x": 100, "y": 100, "z": 1.0}, "measure_range_z"),
        ({"x": 100}, "measure_missing"),
    ):
        with pytest.raises(calib.CalibError, match=code):
            calib.measured(lay, {"xy": 100, "z": 100}, bad)
    assert (
        calib.shrink_value(["99.5%"]) == 99.5 and calib.shrink_value(["nil"]) == 100 and calib.shrink_value(None) == 100
    )
    p = calib.prepare("shrink", {}, {}, {"filament_shrink": ["98%"]})
    assert p == {"xy": 98.0, "z": 100.0}


def test_apply_k2_overrides(tmp_path):
    pr = {"xy_hole_compensation": "0.1", "brim_type": "auto_brim"}
    calib.apply({"kind": "fit", "params": {}}, tmp_path / "x.3mf", pr, [{}], {"nozzle_diameter": ["0.4"]})
    assert pr == {"xy_hole_compensation": "0", "xy_contour_compensation": "0", "brim_type": "no_brim"}
    pr = {}
    calib.apply({"kind": "shrink", "params": {}}, tmp_path / "x.3mf", pr, [{}], {"nozzle_diameter": ["0.4"]})
    assert pr["brim_type"] == "no_brim"
    assert calib.insert(KLIPPER.encode(), "fit", {}, "klipper") == (KLIPPER.encode(), 0)


@needs_orca
def test_k2_fit_from_start_to_model(client, u1, no_spoolman, monkeypatch):
    monkeypatch.setenv("ORCA_MODELS", str(APP_RES / "handy_models"))
    d = client.get("/api/calibrations/tests", params={"printer_id": u1, "tool": 0}).json()
    tests = {t["kind"]: t for t in d["tests"]}
    assert [t["kind"] for t in d["tests"]][-2:] == ["fit", "shrink"]
    assert tests["fit"]["available"] and tests["fit"]["params"] == {} and d["fit"] is None
    assert tests["shrink"]["measured"]
    c = client.post("/api/calibrations", json={"printer_id": u1, "tool": 0, "kind": "fit"}).json()
    assert len(c["layout"]["holes"]) == 6
    _finish_print(c["id"])
    assert client.post(f"/api/calibrations/{c['id']}/measure", json={"x": 100, "y": 100}).status_code == 400
    r = client.post(f"/api/calibrations/{c['id']}/choice", json={"choice": 4})
    assert r.json()["value"] == 0.2 and r.json()["result"] == {"xy_hole_compensation": 0.2}
    a = client.post(f"/api/calibrations/{c['id']}/apply", json={"suffix": "kalibriert"}).json()
    assert a["status"] == "applied" and a["applied"]["new"] == {"xy_hole_compensation": 0.2}
    assert a["profile_id"] is None and _slots(u1) == {}  # no profile, no slot change
    assert manager.adapters[u1].sent == [] and no_spoolman == []
    fits = client.get("/api/calibrations/fits", params={"printer_id": u1}).json()["fits"]
    assert [(f["material"], f["clearance"]) for f in fits] == [("PLA", 0.2)]
    d = client.get("/api/calibrations/tests", params={"printer_id": u1, "tool": 0}).json()
    assert d["fit"]["clearance"] == 0.2
    # a second test replaces the value
    c2 = client.post("/api/calibrations", json={"printer_id": u1, "tool": 0, "kind": "fit"}).json()
    _finish_print(c2["id"])
    client.post(f"/api/calibrations/{c2['id']}/choice", json={"choice": 3})
    a2 = client.post(f"/api/calibrations/{c2['id']}/apply", json={}).json()
    assert a2["applied"]["old"] == {"xy_hole_compensation": 0.2}
    assert [f["clearance"] for f in client.get("/api/calibrations/fits").json()["fits"]] == [0.1]

    # "use for this model": only on request, as the next print's suggestion
    conn = db.connect()
    try:
        fid = conn.execute(
            "INSERT INTO files(user_id, name, ext, size, sha256, analysis, kind) "
            "VALUES (1, 'clip.stl', '.stl', 1, '', '{}', 'model')"
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    assert client.get(f"/api/files/{fid}/prefs").json()["next"] is None
    body = {"file_id": fid, "printer_id": u1, "material": "PLA-CF", "before": 0}
    r = client.post("/api/calibrations/fits/apply", json=body)
    assert r.status_code == 200, r.text
    nxt = client.get(f"/api/files/{fid}/prefs").json()["next"]
    assert nxt["advanced"] == {"xy_hole_compensation": 0.1}
    assert nxt["items"] == [
        {
            "id": f"fit:{c2['id']}",
            "problem": "fit",
            "field": "xy_hole_compensation",
            "before": 0,
            "after": 0.1,
            "unit": "mm",
        }
    ]
    assert (
        client.post("/api/calibrations/fits/apply", json={**body, "material": "PETG"}).json()["detail"]["code"]
        == "fit_missing"
    )
    assert client.post("/api/calibrations/fits/apply", json={**body, "file_id": c2["file_id"] or 9999}).status_code in (
        404,
        409,
    )


@needs_orca
def test_k2_shrink_from_start_to_profile(client, u1, no_spoolman):
    c = client.post("/api/calibrations", json={"printer_id": u1, "tool": 0, "kind": "shrink"}).json()
    assert c["layout"]["measure"] == {"x": 100.0, "y": 100.0, "z": 10.0} and c["params"]["xy"] == 100
    assert c["base"]["values"]["filament_shrink"] == 100
    _finish_print(c["id"])
    assert client.post(f"/api/calibrations/{c['id']}/choice", json={"choice": 1}).status_code == 400
    r = client.post(f"/api/calibrations/{c['id']}/measure", json={"x": 95, "y": 100})
    assert r.json()["detail"]["code"] == "measure_range_x"
    r = client.post(f"/api/calibrations/{c['id']}/measure", json={"x": 99.4, "y": 99.6, "z": 9.9})
    assert r.status_code == 200, r.text
    assert r.json()["result"] == {"filament_shrink": 99.5, "filament_shrinkage_compensation_z": 99.0}
    a = client.post(f"/api/calibrations/{c['id']}/apply", json={"suffix": "kalibriert"}).json()["applied"]
    assert a["new"] == {"filament_shrink": 99.5, "filament_shrinkage_compensation_z": 99.0}
    assert a["old"] == {"filament_shrink": 100, "filament_shrinkage_compensation_z": 100}
    prof = client.get(f"/api/profiles/{a['profile_id']}").json()
    assert prof["set"]["filament_shrink"] == 99.5
    conn = db.connect()
    try:
        data = json.loads(conn.execute("SELECT data FROM user_profiles WHERE id = ?", (a["profile_id"],)).fetchone()[0])
    finally:
        conn.close()
    assert data["filament_shrink"] == "99.5%" and data["filament_shrinkage_compensation_z"] == "99.0%"
    assert manager.adapters[u1].sent == [] and no_spoolman == []


# --- K3: overhangs and bridges -------------------------------------------------------------


def _closed(verts, tris) -> float:
    """Volume of a mesh; fails if an edge is not shared by exactly two triangles in opposite directions."""
    edges = {}
    vol = 0.0
    for a, b, c in tris:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = verts[a], verts[b], verts[c]
        vol += (ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)) / 6
        for e in ((a, b), (b, c), (c, a)):
            edges[e] = edges.get(e, 0) + 1
    assert all(n == 1 and edges.get((e[1], e[0])) == 1 for e, n in edges.items())
    return vol


def test_k3_parts_are_closed_solids():
    w, h, d = calib.OVERHANG_FIN
    for a in (30, 45, 70):
        vol = _closed(*calib.prism(calib.overhang_fin(a), d))
        assert vol == pytest.approx((w * h + h * h * math.tan(math.radians(a)) / 2) * d, rel=1e-6)
    pw, ph, pd = calib.BRIDGE_PILLAR
    vol = _closed(*calib.prism(calib.bridge_profile(30), pd))
    assert vol == pytest.approx((2 * pw * ph + 30 * calib.BRIDGE_DECK) * pd, rel=1e-6)
    # the fin's front leans out by the angle from vertical
    p = calib.overhang_fin(45)
    assert p[2][0] - p[1][0] == pytest.approx(h)


def test_k3_build_overhang(tmp_path):
    bed = {"printable_area": ["0x0", "256x0", "256x256", "0x256"]}
    assert calib.available("overhang") and calib.default_params("overhang", "PLA") == {}
    lay = calib.build("overhang", tmp_path / "o.3mf", bed, {})
    assert [f["angle"] for f in lay["fins"]] == list(range(30, 75, 5))
    assert [b["length"] for b in lay["bridges"]] == [10, 20, 30, 40, 50] and lay["max_angle"] == 65
    w, d = lay["size"]
    assert w < 200 and d < 60  # fits every printer
    # parts don't touch each other and stay on the plate
    boxes = [x["box"] for x in lay["fins"] + lay["bridges"]]
    for i, a in enumerate(boxes):
        assert 0 <= a[0] < a[2] <= w + 1e-6 and 0 <= a[1] < a[3] <= d + 1e-6
        for b in boxes[i + 1 :]:
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
    model = _model(tmp_path / "o.3mf")
    assert model.count("<object ") == 14 and model.count("<item ") == 14
    # centred on the bed
    t = re.search(r'transform="([^"]+)"', model)[1].split()
    assert float(t[9]) == pytest.approx(128 - w / 2, abs=0.01) and float(t[10]) == pytest.approx(128 - d / 2, abs=0.01)


def test_k3_results():
    lay = {
        "fins": [{"n": i + 1, "angle": a} for i, a in enumerate(range(30, 75, 5))],
        "bridges": [{"n": i + 1, "length": n} for i, n in enumerate((10, 20, 30, 40, 50))],
    }
    assert calib.overhang_result(lay, 5, 3) == {"value": 50, "values": {"overhang_angle": 50, "bridge_length": 30}}
    # at most 65° is kept, even when 70° looked clean
    assert calib.overhang_result(lay, 9, 5)["values"] == {"overhang_angle": 65, "bridge_length": 50}
    with pytest.raises(calib.CalibError):
        calib.overhang_result(lay, 10, 1)
    with pytest.raises(calib.CalibError):
        calib.overhang_result(lay, 1, 6)


def test_apply_k3_overrides(tmp_path):
    pr = {"enable_support": "1", "brim_type": "no_brim", "bridge_speed": "30"}
    calib.apply({"kind": "overhang", "params": {}}, tmp_path / "x.3mf", pr, [{}], {"nozzle_diameter": ["0.4"]})
    # no supports (that is the test), the bridge settings stay the profile's
    assert pr == {
        "enable_support": "0",
        "brim_type": "outer_only",
        "brim_width": "3",
        "brim_object_gap": "0",
        "bridge_speed": "30",
    }
    assert calib.insert(KLIPPER.encode(), "overhang", {}, "klipper") == (KLIPPER.encode(), 0)


@needs_orca
def test_k3_from_start_to_limits(client, u1, no_spoolman):
    d = client.get("/api/calibrations/tests", params={"printer_id": u1, "tool": 0}).json()
    tests = {t["kind"]: t for t in d["tests"]}
    assert tests["overhang"]["available"] and tests["overhang"]["params"] == {} and d["overhang_limits"] is None
    c = client.post("/api/calibrations", json={"printer_id": u1, "tool": 0, "kind": "overhang"}).json()
    assert len(c["layout"]["fins"]) == 9 and len(c["layout"]["bridges"]) == 5
    _finish_print(c["id"])
    # fin and bridge one after the other: the result is there once both are tapped
    r = client.post(f"/api/calibrations/{c['id']}/choice", json={"choice": 6}).json()
    assert r["picks"] == {"fin": 6} and r["result"] is None and r["choice"] == 6
    assert client.post(f"/api/calibrations/{c['id']}/apply", json={}).json()["detail"]["code"] == "choice_missing"
    r = client.post(f"/api/calibrations/{c['id']}/choice", json={"bridge": 4}).json()
    assert r["picks"] == {"fin": 6, "bridge": 4} and r["result"] == {"overhang_angle": 55, "bridge_length": 40}
    assert client.post(f"/api/calibrations/{c['id']}/choice", json={"bridge": 9}).status_code == 400
    assert client.post(f"/api/calibrations/{c['id']}/choice", json={}).status_code == 400
    a = client.post(f"/api/calibrations/{c['id']}/apply", json={"suffix": "kalibriert"}).json()
    assert a["status"] == "applied" and a["applied"]["new"] == {"overhang_angle": 55, "bridge_length": 40}
    assert a["applied"]["old"] == {"overhang_angle": None, "bridge_length": None}
    assert a["profile_id"] is None and _slots(u1) == {}  # no profile, no slot change
    assert manager.adapters[u1].sent == [] and no_spoolman == []
    lim = client.get("/api/calibrations/limits", params={"printer_id": u1}).json()["limits"]
    assert [(x["material"], x["overhang_angle"], x["bridge_length"]) for x in lim] == [("PLA", 55, 40)]
    # the print page asks for its printer and material: the base material counts for a variant
    m = client.get("/api/calibrations/limits", params={"printer_id": u1, "material": "PLA Matte"}).json()["match"]
    assert (m["overhang_angle"], m["bridge_length"]) == (55, 40)
    assert client.get("/api/calibrations/limits", params={"printer_id": u1, "material": "PETG"}).json()["match"] is None
    d = client.get("/api/calibrations/tests", params={"printer_id": u1, "tool": 0}).json()
    assert d["overhang_limits"]["overhang_angle"] == 55
    # a second test replaces the values, 70° is kept as 65°
    c2 = client.post("/api/calibrations", json={"printer_id": u1, "tool": 0, "kind": "overhang"}).json()
    _finish_print(c2["id"])
    client.post(f"/api/calibrations/{c2['id']}/choice", json={"choice": 9, "bridge": 2})
    a2 = client.post(f"/api/calibrations/{c2['id']}/apply", json={}).json()
    assert a2["applied"]["old"] == {"overhang_angle": 55, "bridge_length": 40}
    assert a2["applied"]["new"] == {"overhang_angle": 65, "bridge_length": 20}
    assert [
        (x["overhang_angle"], x["bridge_length"]) for x in client.get("/api/calibrations/limits").json()["limits"]
    ] == [(65, 20)]
    # the learning path counts the test
    steps = {s["id"]: s for s in client.get("/api/learn").json()["steps"]}
    assert steps["calib_overhang"]["done"]


# --- X1: the printer's own flow dynamics calibration -------------------------------------------


def test_auto_flow_dynamics_only_x1():
    from app.engine import catalog

    assert catalog.auto_flow_dynamics("bambu_x1c")
    assert not catalog.auto_flow_dynamics("bambu_p1s")
    assert not catalog.auto_flow_dynamics("snapmaker_u1")
    assert not catalog.auto_flow_dynamics("nope") and not catalog.auto_flow_dynamics(None)


def test_pa_calibrated():
    assert calibration.pa_calibrated({"enable_pressure_advance": ["1"], "pressure_advance": ["0.03"]})
    assert calibration.pa_calibrated({"enable_pressure_advance": True})
    assert not calibration.pa_calibrated({"enable_pressure_advance": ["0"], "pressure_advance": ["0.02"]})
    assert not calibration.pa_calibrated({})


@needs_orca
def test_pressure_advance_per_slot(client, u1):
    r = client.get("/api/calibrations/pressure-advance", params={"printer_id": u1})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["auto_flow"] is False and "1" in d["tools"]
    conn = db.connect()
    try:
        user = dict(conn.execute("SELECT * FROM users WHERE role = 'admin'").fetchone())
        asyncio.run(
            tuning.apply_filament(conn, user, u1, 1, {"enable_pressure_advance": True, "pressure_advance": 0.031})
        )
    finally:
        conn.close()
    assert client.get("/api/calibrations/pressure-advance", params={"printer_id": u1}).json()["tools"]["1"] is True
    assert client.get("/api/calibrations/pressure-advance", params={"printer_id": 999}).status_code == 404
    info = client.get("/api/calibrations/tests", params={"printer_id": u1, "tool": 1}).json()
    assert info["printer"]["auto_flow"] is False
