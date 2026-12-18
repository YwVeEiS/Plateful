import re
import struct
import zipfile

import pytest

from app.engine import scene

ID = [1, 0, 0, 0, 1, 0, 0, 0, 1]

MODEL = """<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
 xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06">
 <resources><object id="2" type="model"/><object id="4" type="model"/><object id="6" type="model"/></resources>
 <build>
  <item objectid="2" p:UUID="00000002-aaaa" transform="1 0 0 0 1 0 0 0 1 128 128 30" printable="1"/>
  <item objectid="4" p:UUID="00000004-aaaa" transform="1 0 0 0 1 0 0 0 1 131.5 -168 4.9" printable="1"/>
  <item objectid="6" p:UUID="00000006-aaaa" transform="1 0 0 0 1 0 0 0 1 433.2 111 12.4" printable="1"/>
 </build>
</model>"""

SETTINGS = """<?xml version="1.0" encoding="UTF-8"?>
<config>
  <object id="2"><metadata key="name" value="Box"/></object>
  <object id="4"><metadata key="name" value="Clip hinten"/></object>
  <object id="6"><metadata key="name" value="Clip vorne"/></object>
  <plate><metadata key="plater_id" value="1"/>
    <model_instance><metadata key="object_id" value="2"/><metadata key="instance_id" value="0"/></model_instance>
  </plate>
  <plate><metadata key="plater_id" value="2"/>
    <model_instance><metadata key="object_id" value="6"/><metadata key="instance_id" value="0"/></model_instance>
  </plate>
  <plate><metadata key="plater_id" value="3"/>
    <model_instance><metadata key="object_id" value="4"/><metadata key="instance_id" value="0"/></model_instance>
  </plate>
  <assemble><assemble_item object_id="2" instance_id="0" transform="1 0 0 0 1 0 0 0 1 0 0 0"/></assemble>
</config>"""


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "p.3mf"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("3D/3dmodel.model", MODEL)
        z.writestr("Metadata/model_settings.config", SETTINGS)
        z.writestr("Metadata/project_settings.config", '{"printable_area": ["0x0", "256x0", "256x256", "0x256"]}')
    return p


def test_plate_scene(project):
    # three plates → two columns; spacing 1.2 × bed
    s2 = scene.plate_scene(project, 2)
    assert s2["origin"] == [pytest.approx(307.2), 0]
    assert [(i["index"], i["name"]) for i in s2["items"]] == [(2, "Clip vorne")]
    assert s2["items"][0]["m"][9:] == [pytest.approx(126.0), 111, 12.4]
    s3 = scene.plate_scene(project, 3)
    assert s3["origin"] == [0, pytest.approx(-307.2)] and s3["items"][0]["m"][10] == pytest.approx(139.2)


def test_clean_edit():
    ok = scene.clean_edit([{"src": 1, "m": ID + [10, 20, 0]}], 3)
    assert ok == [{"src": 1, "m": [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 10.0, 20.0, 0.0]}]
    assert scene.clean_edit(None, 3) is None
    for bad in (
        [],
        [{"src": 3, "m": ID + [0, 0, 0]}],
        [{"src": 0, "m": ID}],
        [{"src": True, "m": ID + [0, 0, 0]}],
        [{"src": 0, "m": [0] * 12}],
        [{"src": 0, "m": ID[:8] + [float("nan"), 0, 0, 0]}],
    ):
        with pytest.raises(scene.EditError):
            scene.clean_edit(bad, 3)


def test_edit_project(project, tmp_path):
    out = tmp_path / "e.3mf"
    scene.edit_project(project, out, [{"src": 2, "m": ID + [60, 60, 12.4]}, {"src": 2, "m": ID + [200, 60, 12.4]}])
    with zipfile.ZipFile(out) as z:
        model = z.read("3D/3dmodel.model").decode()
        cfg = z.read("Metadata/model_settings.config").decode()
    items = re.findall(r"<item [^>]*/>", model)
    assert len(items) == 2 and all('objectid="6"' in i for i in items)
    assert 'transform="1 0 0 0 1 0 0 0 1 60 60 12.4"' in items[0]
    uuids = [re.search(r'p:UUID="([^"]*)"', i).group(1) for i in items]
    assert uuids[0] == "00000006-aaaa" and uuids[1] != uuids[0]
    # one plate without fixed assignment, assembly view empty
    assert cfg.count("<plate>") == 1 and "model_instance" not in cfg and "assemble_item" not in cfg
    assert '<object id="4">' in cfg


def test_write_mesh_3mf(tmp_path):
    # tetrahedron as a binary STL
    v = [(0, 0, 0), (10, 0, 0), (0, 10, 0), (0, 0, 10)]
    faces = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]
    data = b"\0" * 80 + struct.pack("<I", 4)
    for f in faces:
        data += struct.pack("<3f", 0, 0, 0) + b"".join(struct.pack("<3f", *v[i]) for i in f) + b"\0\0"
    stl = tmp_path / "t.stl"
    stl.write_bytes(data)
    verts, tris = scene.read_mesh(stl)
    assert len(verts) == 4 and len(tris) == 4
    out = tmp_path / "t.3mf"
    scene.write_mesh_3mf(stl, out, [{"src": 0, "m": ID + [50, 50, 0]}, {"src": 0, "m": ID + [100, 50, 0]}], "Te<st")
    with zipfile.ZipFile(out) as z:
        model = z.read("3D/3dmodel.model").decode()
    assert model.count("<vertex ") == 4 and model.count("<triangle ") == 4
    assert model.count('<item objectid="1"') == 2 and 'name="Test"' in model


def test_read_obj(tmp_path):
    p = tmp_path / "q.obj"
    p.write_text("v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1/1 2/2 3/3 4/4\n")
    verts, tris = scene.read_mesh(p)
    assert len(verts) == 4 and tris == [(0, 1, 2), (0, 2, 3)]


# --- Malen (M5) ---


def _pack(arr: bytes) -> str:
    import base64
    import gzip

    return base64.b64encode(gzip.compress(arr)).decode()


def test_encode_leaf():
    # like Orca/Farbwerk: 0 = empty, 1 → "4", 2 → "8", from 3 on two nibbles
    assert [scene.encode_leaf(s) for s in (0, 1, 2, 3, 4, 16)] == ["", "4", "8", "0C", "1C", "DC"]


def test_clean_paint():
    K = scene.KEEP
    p = scene.clean_paint([{"key": "mesh", "n": 4, "color": _pack(bytes([0, 2, K, 3])), "seam": _pack(bytes([K] * 4))}])
    assert p == {"mesh": {"n": 4, "color": bytes([0, 2, K, 3])}}  # layers of only "unchanged" are dropped
    assert scene.paint_colors(p) == 3
    assert scene.paint_layers(p) == ["color"]
    # 3MF: 0 means "remove painting" and is kept
    p = scene.clean_paint([{"key": "3D/Objects/object_1.model#1", "n": 2, "supports": _pack(bytes([0, 1]))}])
    assert p["3D/Objects/object_1.model#1"]["supports"] == bytes([0, 1])
    assert scene.paint_enforces_supports(p)
    assert scene.clean_paint([]) is None
    for bad in (
        [{"key": "../x.model#1", "n": 4, "color": _pack(bytes(4))}],  # not a valid key
        [{"key": 0, "n": 4, "color": _pack(bytes(4))}],
        [{"key": "mesh", "n": 5, "color": _pack(bytes(4))}],  # length doesn't fit
        [{"key": "mesh", "n": 4, "supports": _pack(bytes([3, 0, 0, 0]))}],  # supports only 0..2
        [{"key": "mesh", "n": 4, "color": "kein base64!"}],
        [{"key": "mesh", "n": 4, "color": _pack(bytes(10_000))}],  # too large unpacked
    ):
        with pytest.raises(scene.EditError):
            scene.clean_paint(bad)


def test_paint_project(tmp_path):
    K = scene.KEEP
    obj = (
        '<model><resources><object id="1" type="model"><mesh><vertices/><triangles>'
        '<triangle v1="0" v2="1" v3="2" paint_color="0C"/>'
        '<triangle v1="0" v2="1" v3="3" slic3rpe:mmu_segmentation="8"/>'
        '<triangle v1="1" v2="2" v3="3" paint_supports="4"/>'
        "</triangles></mesh></object>"
        '<object id="2" type="model"><mesh><vertices/><triangles><triangle v1="0" v2="1" v3="2"/></triangles></mesh></object>'
        "</resources></model>"
    )
    src = tmp_path / "in.3mf"
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("3D/3dmodel.model", "<model/>")
        z.writestr("3D/Objects/object_1.model", obj)
    out = tmp_path / "out.3mf"
    paint = {"3D/Objects/object_1.model#1": {"n": 3, "color": bytes([K, 4, 0]), "supports": bytes([K, 2, 0])}}
    scene.paint_project(src, out, paint)
    with zipfile.ZipFile(out) as z:
        tris = re.findall(r"<triangle [^>]*/>", z.read("3D/Objects/object_1.model").decode())
    assert 'paint_color="0C"' in tris[0]  # unchanged
    assert 'paint_color="1C"' in tris[1] and "mmu_segmentation" not in tris[1] and 'paint_supports="8"' in tris[1]
    assert "paint_color" not in tris[2] and "paint_supports" not in tris[2]  # entfernt
    assert tris[3] == '<triangle v1="0" v2="1" v3="2"/>'  # other object stays
    for bad in (
        {"3D/Objects/object_1.model#1": {"n": 4, "color": bytes([1] * 4)}},  # number of triangles
        {"3D/Objects/object_9.model#1": {"n": 1, "color": bytes([1])}},  # file missing
        {"3D/Objects/object_1.model#7": {"n": 1, "color": bytes([1])}},
    ):  # object missing
        with pytest.raises(scene.EditError):
            scene.paint_project(src, out, bad)


def test_write_mesh_3mf_paint(tmp_path):
    # tetrahedron with a degenerate triangle at position 1: painting counts by the file's triangles
    v = [(0, 0, 0), (10, 0, 0), (0, 10, 0), (0, 0, 10)]
    faces = [(0, 2, 1), (0, 0, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]
    data = b"\0" * 80 + struct.pack("<I", len(faces))
    for f in faces:
        data += struct.pack("<3f", 0, 0, 0) + b"".join(struct.pack("<3f", *v[i]) for i in f) + b"\0\0"
    stl = tmp_path / "t.stl"
    stl.write_bytes(data)
    out = tmp_path / "t.3mf"
    paint = {"n": 5, "color": bytes([2, 1, 0, 4, scene.KEEP]), "supports": bytes([0, 0, 1, 0, 2])}
    scene.write_mesh_3mf(stl, out, [{"src": 0, "m": ID + [50, 50, 0]}], "T", paint)
    with zipfile.ZipFile(out) as z:
        model = z.read("3D/3dmodel.model").decode()
    tris = re.findall(r"<triangle [^>]*/>", model)
    assert len(tris) == 4
    assert 'paint_color="8"' in tris[0] and "paint_supports" not in tris[0]
    assert "paint_color" not in tris[1] and 'paint_supports="4"' in tris[1]
    assert 'paint_color="1C"' in tris[2]
    assert 'paint_supports="8"' in tris[3]
    with pytest.raises(scene.EditError):
        scene.write_mesh_3mf(stl, out, [{"src": 0, "m": ID + [50, 50, 0]}], "T", {"color": bytes(4)})


def test_grow_filaments():
    from app.engine import files3d

    cfg = {
        "filament_settings_id": ["A", "B"],
        "filament_colour": ["#111111", "#222222"],
        "nozzle_temperature": ["200", "201", "210", "211"],
        "filament_self_index": ["1", "1", "2", "2"],
        "flush_volumes_matrix": ["0", "100", "200", "0"],
        "printable_area": ["0x0", "1x1"],
        "inner_wall_speed": ["300", "400", "500", "600"],
        "wipe_tower_x": ["165"],
    }
    files3d.grow_filaments(cfg, 3, {"printable_area"}, set(), ["#000000", "#000000", "#30D158"])
    assert cfg["filament_settings_id"] == ["A", "B", "B"]
    assert cfg["filament_colour"] == ["#111111", "#222222", "#30D158"]
    assert cfg["nozzle_temperature"] == ["200", "201", "210", "211", "210", "211"]
    assert cfg["filament_self_index"] == ["1", "1", "2", "2", "3", "3"]
    assert cfg["flush_volumes_matrix"] == ["0", "100", "200", "200", "0", "200", "200", "200", "0"]
    assert cfg["printable_area"] == ["0x0", "1x1"]  # Maschine
    assert cfg["inner_wall_speed"] == ["300", "400", "500", "600"]  # process per nozzle, not a filament value
    assert cfg["wipe_tower_x"] == ["165"]


def test_tree_states():
    assert scene.tree_states("4801C3", 16) == {0, 1, 2, 4}  # 4 Kinder: 1, 2, 0, 4
    assert scene.tree_states("0C", 16) == {3}
    for bad in ("", "3", "4801C", "4801C33", "G", "08", "48013"):  # too short, too long, not hex, state too high …
        with pytest.raises(scene.EditError):
            scene.tree_states(bad, 2 if bad == "08" else 16)
    with pytest.raises(scene.EditError):
        scene.tree_states("4801C3", 2)  # state 4 for supports


def test_clean_paint_trees(tmp_path):
    K, T = scene.KEEP, scene.TREE
    item = {"key": "mesh", "n": 3, "color": _pack(bytes([T, K, 2])), "color_tree": _pack(b"0 4801C3\n")}
    p = scene.clean_paint([item])
    assert p["mesh"]["color_tree"] == {0: "4801C3"}
    assert scene.paint_colors(p) == 4
    for bad in (
        {**item, "color_tree": _pack(b"1 4801C3\n")},  # triangle 1 is not a tree
        {**item, "color_tree": _pack(b"0 4801C\n")},  # kaputter Code
        {key: v for key, v in item.items() if key != "color_tree"},  # tree missing
        {**item, "color_tree": _pack(b"0 4801C3\n0 4\n")},  # doppelt
    ):
        with pytest.raises(scene.EditError):
            scene.clean_paint([bad])
    # writing: the tree code ends up unchanged in the triangle
    v = [(0, 0, 0), (10, 0, 0), (0, 10, 0), (0, 0, 10)]
    faces = [(0, 2, 1), (0, 1, 3), (0, 3, 2)]
    data = b"\0" * 80 + struct.pack("<I", len(faces))
    for f in faces:
        data += struct.pack("<3f", 0, 0, 0) + b"".join(struct.pack("<3f", *v[i]) for i in f) + b"\0\0"
    stl = tmp_path / "t.stl"
    stl.write_bytes(data)
    out = tmp_path / "t.3mf"
    scene.write_mesh_3mf(stl, out, [{"src": 0, "m": ID + [50, 50, 0]}], "T", p["mesh"])
    with zipfile.ZipFile(out) as z:
        tris = re.findall(r"<triangle [^>]*/>", z.read("3D/3dmodel.model").decode())
    assert 'paint_color="4801C3"' in tris[0] and "paint_color" not in tris[1] and 'paint_color="8"' in tris[2]


# --- Parts and height ranges (M7) ---


def _box_tris(cx, cy, cz, s):
    """Cube as triangles (Float32, outward-positive)."""
    h = s / 2
    c = [(cx + x * h, cy + y * h, cz + z * h) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    q = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    out = []
    for a, b, cc, d in q:
        for t in ((a, b, cc), (a, cc, d)):
            for i in t:
                out += c[i]
    return struct.pack(f"<{len(out)}f", *out)


def _cube_stl(path, s=20):
    raw = _box_tris(0, 0, s / 2, s)
    n = len(raw) // 36
    data = b"\0" * 80 + struct.pack("<I", n)
    for k in range(n):
        data += struct.pack("<3f", 0, 0, 0) + raw[k * 36 : (k + 1) * 36] + b"\0\0"
    path.write_bytes(data)


def _parts():
    return {
        "0": {
            "parts": [
                {"kind": "negative", "name": "Loch", "mesh": _pack(_box_tris(0, 0, 10, 6))},
                {
                    "kind": "modifier",
                    "name": "Dicht",
                    "mesh": _pack(_box_tris(5, 5, 5, 8)),
                    "settings": {"sparse_infill_density": 80, "wall_loops": 4},
                },
            ],
            "ranges": [{"min_z": 12, "max_z": 20, "settings": {"layer_height": 0.12, "extruder": 2}}],
        }
    }


def test_clean_parts():
    p = scene.clean_parts(_parts(), 1)
    assert [x["kind"] for x in p[0]["parts"]] == ["negative", "modifier"]
    mixed = {
        "0": {"parts": [{"kind": k, "mesh": _pack(_box_tris(0, 0, 0, 1))} for k in ("part", "modifier", "negative")]}
    }
    assert [x["kind"] for x in scene.clean_parts(mixed, 1)[0]["parts"]] == ["negative", "modifier", "part"]
    assert p[0]["parts"][1]["settings"] == {"sparse_infill_density": "80%", "wall_loops": "4"}
    assert p[0]["ranges"][0]["settings"]["layer_height"] == "0.12"
    for bad in (
        {"1": {"parts": []}},
        {"0": {"parts": [{"kind": "x", "mesh": ""}]}},
        ["x"],
        {"0": {"parts": [{"kind": "modifier", "mesh": _pack(b"\0" * 10)}]}},
        {"0": {"ranges": [{"min_z": 5, "max_z": 2}]}},
        {"0": {"parts": [{"kind": "modifier", "mesh": _pack(_box_tris(0, 0, 0, 1)), "settings": {"bogus": 1}}]}},
    ):
        with pytest.raises(scene.EditError):
            scene.clean_parts(bad, 1)


def test_write_mesh_3mf_parts(tmp_path):
    stl = tmp_path / "c.stl"
    _cube_stl(stl)
    out = tmp_path / "c.3mf"
    scene.write_mesh_3mf(
        stl, out, [{"src": 0, "m": ID + [100, 100, 0]}], "Würfel", None, scene.clean_parts(_parts(), 1)
    )
    with zipfile.ZipFile(out) as z:
        model = z.read("3D/3dmodel.model").decode()
        cfg = z.read("Metadata/model_settings.config").decode()
        rng = z.read("Metadata/layer_config_ranges.xml").decode()
    assert model.count("<component ") == 3 and model.count("<item ") == 1
    assert cfg.count("<part ") == 3 and 'subtype="negative_part"' in cfg and 'subtype="modifier_part"' in cfg
    assert 'key="sparse_infill_density" value="80%"' in cfg
    assert '<object id="1">' in rng and 'opt_key="layer_height">0.12<' in rng


def test_parts_project_inline(project, tmp_path):
    # object 4 gets a mesh directly in the object, plus a part (source 1 = object 4)
    src = tmp_path / "m.3mf"
    with zipfile.ZipFile(project) as zin, zipfile.ZipFile(src, "w") as z:
        for i in zin.infolist():
            d = zin.read(i.filename).decode()
            if i.filename == "3D/3dmodel.model":
                d = d.replace(
                    '<object id="4" type="model"/>',
                    '<object id="4" type="model"><mesh><vertices/><triangles/></mesh></object>',
                )
            z.writestr(i.filename, d)
    out = tmp_path / "o.3mf"
    parts = scene.clean_parts({"1": _parts()["0"]}, 3)
    scene.parts_project(src, out, parts, scene.source_objects(src))
    with zipfile.ZipFile(out) as z:
        model = z.read("3D/3dmodel.model").decode()
        cfg = z.read("Metadata/model_settings.config").decode()
        rng = z.read("Metadata/layer_config_ranges.xml").decode()
    obj4 = re.search(r'<object id="4".*?</object>', model, re.S).group(0)
    assert obj4.count("<component ") == 3 and "<mesh>" not in obj4
    block = re.search(r'<object id="4">.*?</object>', cfg, re.S).group(0)
    assert block.count("<part ") == 2 and 'id="2" subtype="negative_part"' in block
    assert '<object id="2">' in rng  # object 4 is the second one in the build


def test_parts_project_components(tmp_path):
    # Bambu layout: object made of components with p:path
    model = MODEL.replace(
        '<object id="2" type="model"/>',
        '<object id="2" type="model"><components><component p:path="/3D/Objects/o.model" '
        'objectid="1" transform="1 0 0 0 1 0 0 0 1 0 0 0"/></components></object>',
    )
    src = tmp_path / "b.3mf"
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("3D/3dmodel.model", model)
        z.writestr(
            "3D/_rels/3dmodel.model.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/Objects/o.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
        )
        z.writestr(
            "Metadata/model_settings.config",
            SETTINGS.replace(
                '<object id="2"><metadata key="name" value="Box"/></object>',
                '<object id="2"><metadata key="name" value="Box"/><part id="1" subtype="normal_part"/></object>',
            ),
        )
    out = tmp_path / "o.3mf"
    scene.parts_project(
        src, out, {0: {"parts": scene.clean_parts(_parts(), 1)[0]["parts"], "ranges": []}}, scene.source_objects(src)
    )
    with zipfile.ZipFile(out) as z:
        m = z.read("3D/3dmodel.model").decode()
        side = z.read(scene.PARTS_FILE).decode()
        rels = z.read("3D/_rels/3dmodel.model.rels").decode()
        cfg = z.read("Metadata/model_settings.config").decode()
        assert "Metadata/layer_config_ranges.xml" not in z.namelist()
    assert m.count(f'p:path="/{scene.PARTS_FILE}"') == 2 and side.count("<object ") == 2
    assert scene.PARTS_FILE in rels and "rel-1" in rels
    box = re.search(r'<object id="2">.*?</object>', cfg, re.S).group(0)
    assert 'id="2" subtype="negative_part"' in box and 'id="3" subtype="modifier_part"' in box


# --- Mischfarben ---


def test_clean_mixes():
    assert (
        scene.clean_mixes([{"a": 1, "b": 2, "ratio": 30}, {"a": 2, "b": 1, "ratio": 50}], 2) == "1,2,1,1,30;2,1,1,1,50"
    )
    assert scene.clean_mixes([], 2) == ""
    for bad in (
        [{"a": 1, "b": 1, "ratio": 50}],
        [{"a": 1, "b": 3, "ratio": 50}],
        [{"a": 1, "b": 2, "ratio": 99}],
        [{"a": 1}],
        "x",
        [{"a": 1, "b": 2, "ratio": 50}] * 9,
    ):
        with pytest.raises(scene.EditError):
            scene.clean_mixes(bad, 2)


def test_resolve_mixes():
    p = scene.clean_parts(
        {
            "0": {
                "parts": [{"kind": "part", "mesh": _pack(_box_tris(0, 0, 0, 1)), "settings": {"extruder": "m2"}}],
                "ranges": [{"min_z": 1, "max_z": 2, "settings": {"extruder": "m1"}}],
            }
        },
        1,
    )
    assert scene.parts_extruders(p) == 0
    scene.resolve_mixes(p, 4, 2)
    assert p[0]["parts"][0]["settings"]["extruder"] == "6" and p[0]["ranges"][0]["settings"]["extruder"] == "5"
    with pytest.raises(scene.EditError):
        scene.resolve_mixes(
            scene.clean_parts({"0": {"ranges": [{"min_z": 1, "max_z": 2, "settings": {"extruder": "m3"}}]}}, 1), 2, 2
        )
    with pytest.raises(scene.EditError):
        scene.clean_parts({"0": {"ranges": [{"min_z": 1, "max_z": 2, "settings": {"extruder": "m9"}}]}}, 1)


def test_set_object_extruder(project, tmp_path):
    out = tmp_path / "e.3mf"
    scene.set_object_extruder(project, out, 5)
    with zipfile.ZipFile(out) as z:
        cfg = z.read("Metadata/model_settings.config").decode()
    assert cfg.count('key="extruder" value="5"') == 3
    # without settings: gets created
    plain = tmp_path / "plain.3mf"
    with zipfile.ZipFile(project) as zin, zipfile.ZipFile(plain, "w") as z:
        z.writestr("3D/3dmodel.model", zin.read("3D/3dmodel.model"))
    scene.set_object_extruder(plain, out, 3)
    with zipfile.ZipFile(out) as z:
        cfg = z.read("Metadata/model_settings.config").decode()
    assert cfg.count('key="extruder" value="3"') == 3 and cfg.count("<part ") == 3


def test_write_mesh_3mf_extruder(tmp_path):
    stl = tmp_path / "c.stl"
    _cube_stl(stl)
    out = tmp_path / "c.3mf"
    scene.write_mesh_3mf(stl, out, [{"src": 0, "m": ID + [100, 100, 0]}], "W", None, None, 3)
    with zipfile.ZipFile(out) as z:
        assert 'key="extruder" value="3"' in z.read("Metadata/model_settings.config").decode()


def test_project_bed_and_shift_edit(project, tmp_path):
    assert scene.project_bed(project) == [256, 256]
    plain = tmp_path / "plain.3mf"
    with zipfile.ZipFile(plain, "w") as z:
        z.writestr("3D/3dmodel.model", MODEL)
    assert scene.project_bed(plain) is None
    assert scene.bed_size({"printable_area": ["0.5x1", "270.5x1", "270.5x271", "0.5x271"]}) == [270, 270]
    e = scene.shift_edit([{"src": 0, "m": [*ID, 135, 135, 5]}], -7, -7)
    assert e == [{"src": 0, "m": [*ID, 128, 128, 5]}]
