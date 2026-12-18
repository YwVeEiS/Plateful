"""Filamente je Platte in 3MF-Projekten (files3d.analyze)."""

import json
import zipfile

from app.engine import files3d

NS = 'xmlns="http://schemas.microsoft.com/3dformat/core/2015/02" xmlns:p="http://schemas.microsoft.com/3dformat/production/2015/06"'


def _project(tmp_path, objects, plates, painted=(), ranges=None):
    path = tmp_path / "p.3mf"
    root = [f"<model {NS}><resources>"]
    for oid in objects:
        root.append(
            f'<object id="{oid}" type="model"><components>'
            f'<component p:path="/3D/Objects/o{oid}.model" objectid="1"/></components></object>'
        )
    root.append("</resources><build/></model>")
    cfg = ["<config>"]
    for oid, (ext, parts) in objects.items():
        cfg.append(f'<object id="{oid}"><metadata key="name" value="O{oid}"/><metadata key="extruder" value="{ext}"/>')
        for i, (sub, pext) in enumerate(parts):
            cfg.append(f'<part id="{i}" subtype="{sub}"><metadata key="extruder" value="{pext}"/></part>')
        cfg.append("</object>")
    for i, ids in enumerate(plates, 1):
        cfg.append(f'<plate><metadata key="plater_id" value="{i}"/>')
        for oid in ids:
            cfg.append(f'<model_instance><metadata key="object_id" value="{oid}"/></model_instance>')
        cfg.append("</plate>")
    cfg.append("</config>")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("3D/3dmodel.model", "".join(root))
        for oid in objects:
            tri = '<triangle v1="0" v2="1" v3="2"%s/>' % (' paint_color="4"' if oid in painted else "")
            z.writestr(
                f"3D/Objects/o{oid}.model",
                f'<model {NS}><resources><object id="1"><mesh><triangles>{tri}</triangles></mesh></object></resources></model>',
            )
        z.writestr("Metadata/model_settings.config", "".join(cfg))
        z.writestr(
            "Metadata/project_settings.config",
            json.dumps({"filament_colour": ["#FF0000", "#00FF00", "#0000FF", "#FFFFFF"]}),
        )
        if ranges:
            z.writestr("Metadata/layer_config_ranges.xml", ranges)
    return path


def test_filaments_per_plate(tmp_path):
    path = _project(
        tmp_path,
        {
            "1": ("2", []),
            "2": ("1", [("normal_part", "3"), ("negative_part", "4")]),
            "3": ("1", [("modifier_part", "4")]),
        },
        [["1"], ["2"], ["3", "1"]],
    )
    a = files3d.analyze(path, "p.3mf")
    assert a["v"] == files3d.ANALYSIS_VERSION
    assert len(a["filaments"]) == 4
    assert [p.get("filaments") for p in a["plates"]] == [[1], [0, 2], [0, 1, 3]]


def test_painted_and_ranges(tmp_path):
    ranges = '<objects><object id="2"><range min_z="0" max_z="5"><option opt_key="extruder">3</option></range></object></objects>'
    path = _project(tmp_path, {"1": ("1", []), "2": ("1", [])}, [["1"], ["2"]], painted={"1"}, ranges=ranges)
    a = files3d.analyze(path, "p.3mf")
    assert "filaments" not in a["plates"][0]  # painted: unknown, show all
    assert a["plates"][1]["filaments"] == [0, 2]
