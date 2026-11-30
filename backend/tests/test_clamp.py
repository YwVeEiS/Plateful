import json
import zipfile

from app.engine import files3d

LOG = """[trace]   Initializing StaticPrintConfigs
Param values in 3mf/config error: 
tree_support_wall_count: -1 not in range [0,2]
support_angle: 95 not in range [0,90]
run found error, return -18, exit...
"""


def _project(path, cfg):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(files3d.PROJECT_CFG, json.dumps(cfg))
        z.writestr("3D/3dmodel.model", "<model/>")


def test_range_errors_parsed():
    assert files3d.range_errors(LOG) == {"tree_support_wall_count": (0.0, 2.0), "support_angle": (0.0, 90.0)}
    assert files3d.range_errors("alles gut") == {}


def test_clamp_project(tmp_path):
    p = tmp_path / "input.3mf"
    _project(p, {"tree_support_wall_count": "-1", "support_angle": ["95", "30"], "layer_height": "0.2"})
    changed = files3d.clamp_project(p, files3d.range_errors(LOG))
    assert sorted(changed) == ["support_angle", "tree_support_wall_count"]
    cfg = files3d.project_values(p)
    assert cfg["tree_support_wall_count"] == "0"
    assert cfg["support_angle"] == ["90", "30"]
    assert cfg["layer_height"] == "0.2"
    with zipfile.ZipFile(p) as z:
        assert "3D/3dmodel.model" in z.namelist()
    assert not list(tmp_path.glob("*.tmp"))


def test_clamp_nothing_to_do(tmp_path):
    p = tmp_path / "input.3mf"
    _project(p, {"tree_support_wall_count": "1"})
    before = p.read_bytes()
    assert files3d.clamp_project(p, files3d.range_errors(LOG)) == []
    assert p.read_bytes() == before
