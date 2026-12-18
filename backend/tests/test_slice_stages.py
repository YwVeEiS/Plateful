"""The pure stages of preparing a slice (printing/slices.py, start_slice → _prepare_slice)."""

import pytest

from app.engine import scene
from app.printing import slices
from app.printing.slices import SceneEdits, SliceIn, ThenIn

from .test_scene import _pack


def _body(**kw) -> SliceIn:
    return SliceIn(file_id=1, printer_id=1, **kw)


def _no_scene() -> SceneEdits:
    return SceneEdits(edit=None, extra_edits=[], paint=None, parts=None)


def test_calibration_request_keeps_only_the_slot():
    body = _body(
        mapping=[2, 3], paint=[{"key": "mesh"}], extra_plates=[2], use_creator=True, filament_names=["X"], plate=3
    )
    out = slices.calibration_request(body, 1)
    assert out.mapping == [1] and out.paint is None and out.extra_plates == [] and not out.use_creator
    assert out.filament_names == [] and out.plate == 3  # the rest stays
    assert body.mapping == [2, 3]  # the request itself is untouched


def test_clean_scene():
    assert slices.clean_scene(_body(), ".stl", 1) == _no_scene()
    paint = [{"key": "mesh", "n": 2, "color": _pack(bytes([1, 2]))}]
    with pytest.raises(scene.EditError, match="paint_invalid"):
        slices.clean_scene(_body(paint=paint), ".stl", 1)  # STL painting only with an edit
    with pytest.raises(scene.EditError, match="paint_invalid"):
        slices.clean_scene(_body(paint=paint), ".3mf", 1)  # a 3MF names its meshes


def test_plan_filaments():
    fp = slices.plan_filaments([], _no_scene(), [], None)
    assert fp.wanted == [{}] and fp.mix_defs == "" and fp.base_ext is None
    two = [{"type": "PLA"}, {"type": "PETG"}]
    fp = slices.plan_filaments(two, _no_scene(), [{"a": 1, "b": 2, "ratio": 30}], None)
    assert len(fp.wanted) == 2 and fp.mix_defs == "1,2,1,1,30"
    painted = SceneEdits(
        edit=None,
        extra_edits=[],
        paint=scene.clean_paint([{"key": "mesh", "n": 2, "color": _pack(bytes([1, 3]))}]),
        parts=None,
    )
    assert len(slices.plan_filaments(two, painted, [], None).wanted) == 3  # painted colour 3: one more
    with pytest.raises(scene.EditError, match="edit_invalid"):
        slices.plan_filaments(two, _no_scene(), [], 2)  # whole model in filament 2 needs an edit
    edited = SceneEdits(edit=[{}], extra_edits=[], paint=None, parts=None)
    assert slices.plan_filaments(two, edited, [{"a": 1, "b": 2, "ratio": 30}], "m1").base_ext == 3
    assert slices.plan_filaments(two, edited, [], "2").base_ext == 2
    assert slices.plan_filaments(two, edited, [], 1).base_ext is None
    with pytest.raises(scene.EditError, match="mix_unknown"):
        slices.plan_filaments(two, edited, [], "m1")


def test_fill_mapping():
    assert slices.fill_mapping([], 2) == [0, 0]
    assert slices.fill_mapping([3], 3) == [3, 3, 3]
    assert slices.fill_mapping([1, 2, 3], 2) == [1, 2]


def test_pick_system_profiles():
    procs, fils = lambda: {"0.20 Standard"}, lambda: {"Generic PLA", "Generic PETG"}
    assert slices.pick_system_profiles(None, [], ["A", "B"], procs, fils) == (None, ["A", "B"], {})
    name, out, info = slices.pick_system_profiles("0.20 Standard", [None, "Generic PETG"], ["A", "B"], procs, fils)
    assert name == "0.20 Standard" and out == ["A", "Generic PETG"]
    assert info == {"process": "0.20 Standard", "filaments": {"1": "Generic PETG"}}
    for args in (("Draft", []), (None, ["Unknown"])):
        with pytest.raises(ValueError, match="profile_unknown"):
            slices.pick_system_profiles(*args, ["A"], procs, fils)
    never = lambda: pytest.fail("not needed")  # noqa: E731
    slices.pick_system_profiles(None, [None], ["A"], never, never)  # the lists are only read when needed


def test_own_filament_ids():
    tools = [{"index": 0, "profile": {"id": 7}}, {"index": 1, "profile": {"name": "Generic PLA"}}]
    assert slices.own_filament_ids([], [], tools, [0, 1], 2) == [7, None]  # from the slot
    assert slices.own_filament_ids([5], [], tools, [0, 1], 2) == [5, None]  # the request wins
    assert slices.own_filament_ids([], ["Generic PETG"], tools, [0, 1], 2) == [None, None]  # Orca profile by name


def test_slice_params():
    fp = slices.FilamentPlan(wanted=[{}], mix_defs="", base_ext=None)
    kw = dict(
        use_creator=False,
        basic={"quality": "fine"},
        advanced={},
        plate_type="textured",
        mapping=[0],
        filaments=["Generic PLA"],
        own_info={},
        sys_info={},
        s=_no_scene(),
        fp=fp,
        calibration_id=None,
        order_id=None,
    )
    assert slices.slice_params(_body(plate=2), **kw) == {
        "plate": 2,
        "use_creator": False,
        "basic": {"quality": "fine"},
        "plate_type": "textured",
        "mapping": [0],
        "filaments": ["Generic PLA"],
    }
    p = slices.slice_params(_body(device=True), **{**kw, "calibration_id": 4, "order_id": 9, "advanced": {"x": 1}})
    assert p["device"] is True and p["calibration"] == 4 and p["order"] == 9 and p["advanced"] == {"x": 1}


def test_slice_group_and_then():
    assert slices.slice_group(5, 1, [(6, 2)], [(5, 1)]) == [{"id": 5, "plate": 1}, {"id": 6, "plate": 2}]
    assert slices.slice_group(5, 1, [], [(5, 1), (7, 2), (5, 3)]) == [
        {"id": 5, "plate": 1},
        {"id": 7, "plate": 2},
        {"id": 5, "plate": 3},
    ]
    t = slices.then_params(ThenIn(action="queue", options={"timelapse": 1, "evil": True}), [{"id": 5}, {"id": 6}])
    assert t == {
        "action": "queue",
        "options": {"timelapse": True},
        "plate_confirmed": False,
        "group": [5, 6],
        "state": "waiting",
    }


def test_filament_colours():
    from app.engine import slicer

    fils = [{"filament_colour": ["#112233"]}, {}, {}]
    assert slicer.filament_colours(["#AABBCC"], fils) == ["#AABBCC", "#FFFFFF", "#FFFFFF"]
    assert slicer.filament_colours(["bad", "", "#000000"], fils) == ["#112233", "#FFFFFF", "#000000"]
