"""Objects sunk below the bed (engine/sinking.py): Orca's CLI (2.4.1, 2.4.2) crashes on them."""

import re
import zipfile
from collections import Counter

from app.engine import sinking

CUBE_V = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0), (0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)]
CUBE_T = [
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


def mesh(paint=None):
    vx = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in CUBE_V)
    tri = "".join(
        f'<triangle v1="{a}" v2="{b}" v3="{c}"{f" paint_color={chr(34)}{paint}{chr(34)}" if paint else ""}/>'
        for a, b, c in CUBE_T
    )
    return f"<mesh><vertices>{vx}</vertices><triangles>{tri}</triangles></mesh>"


def parse(xml):
    v = [tuple(float(x) for x in m) for m in re.findall(r'x="([^"]+)" y="([^"]+)" z="([^"]+)"', xml)]
    t = [tuple(int(x) for x in m) for m in re.findall(r'v1="(\d+)" v2="(\d+)" v3="(\d+)"', xml)]
    return v, t


def test_part_below_the_bed_is_flattened():
    # cube 10 mm, sunk 3 mm, rotated 90° about x (y → z) and scaled 2× in z: world z = 2·y - 3
    m = [1, 0, 0, 0, 0, 2, 0, -1, 0, 0, 0, -3]
    out = sinking.flatten_mesh(mesh("8"), m)
    v, t = parse(out)
    wz = [x * m[2] + y * m[5] + z * m[8] + m[11] for x, y, z in v]
    assert min(wz) > -1e-6 and abs(max(wz) - 17) < 1e-6
    # closed: every edge in two triangles, once each way
    edges = Counter((a, b) for tri in t for a, b in zip(tri, tri[1:] + tri[:1]))
    assert all(edges[(b, a)] == 1 for (a, b) in edges) and max(edges.values()) == 1
    assert out.count('paint_color="8"') == len(t)  # one colour: kept on the pieces
    # moved straight down in world coordinates: world x, y stay inside the cube's footprint
    assert all(-1e-6 <= x <= 10 + 1e-6 and -10 - 1e-6 <= -z <= 1e-6 for x, _, z in v)


def test_nothing_below_the_bed_stays():
    assert sinking.flatten_mesh(mesh(), [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]) is None


def test_project(tmp_path):
    src, dst = tmp_path / "in.3mf", tmp_path / "out.3mf"
    root = (
        '<model><resources><object id="1" type="model">' + mesh("1C2") + "</object>"
        '<object id="2" type="model">' + mesh() + "</object></resources>"
        '<build><item objectid="1" transform="1 0 0 0 1 0 0 0 1 5 5 -2"/>'
        '<item objectid="2" transform="1 0 0 0 1 0 0 0 1 50 5 0"/></build></model>'
    )
    with zipfile.ZipFile(src, "w") as z:
        z.writestr(sinking.ROOT, root)
        z.writestr("Metadata/other.txt", "x")
    assert sinking.flatten_project(src, dst) == ["3D/3dmodel.model#1"]
    with zipfile.ZipFile(dst) as z:
        xml = z.read(sinking.ROOT).decode()
        assert z.read("Metadata/other.txt") == b"x"
    obj1 = re.search(r'<object id="1".*?</object>', xml, re.S)[0]
    assert min(z for _, _, z in parse(obj1)[0]) == 2  # world z 0
    assert 'paint_color="1C2"' in obj1  # unsplit triangles keep their tree
    assert (
        re.search(r'<object id="2".*?</object>', xml, re.S)[0]
        == re.search(r'<object id="2".*?</object>', root, re.S)[0]
    )
    assert sinking.flatten_project(dst, tmp_path / "again.3mf") == []
