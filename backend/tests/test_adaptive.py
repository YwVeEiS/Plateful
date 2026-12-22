"""Adaptive layer height (engine/adaptive.py): algorithm on generated meshes, smoothing, limits, fixed bands,
the shared profile for a prime tower, writing into the 3MF, the preview API and, with Orca installed, the effect
on the G-code."""

import asyncio
import math
import re
import struct
import zipfile
from pathlib import Path

import pytest

from app import config
from app.engine import adaptive, scene, slicer
from tests.test_machines import APP_PROFILES, lib, needs_profiles  # noqa: F401
from tests.test_print_profiles import _printer

LIM = {"first": 0.25, "layer": 0.2, "min": 0.08, "max": 0.32}
APP_ORCA = Path("/Applications/Snapmaker Orca.app/Contents/MacOS/Snapmaker_Orca")


def _flat(faces) -> list[float]:
    return [c for f in faces for p in f for c in p]


def cube(s=20.0, x=0.0):
    v = [(x + a, b, c) for c in (0, s) for b in (0, s) for a in (0, s)]
    f = [(0, 2, 1), (1, 2, 3), (4, 5, 6), (5, 7, 6), (0, 1, 4), (1, 5, 4)]
    f += [(2, 6, 3), (3, 6, 7), (0, 4, 2), (2, 4, 6), (1, 3, 5), (3, 7, 5)]
    return _flat([[v[i] for i in t] for t in f])


def sphere(r=15.0, n=48):
    def p(i, j):
        th, ph = math.pi * i / n, 2 * math.pi * j / n
        return (r * math.sin(th) * math.cos(ph), r * math.sin(th) * math.sin(ph), r + r * math.cos(th))

    faces = []
    for i in range(n):
        for j in range(n):
            a, b, c, d = p(i, j), p(i + 1, j), p(i + 1, j + 1), p(i, j + 1)
            faces += [(a, b, c), (a, c, d)]
    return _flat(faces)


def cone(r=20.0, h=10.0, n=64):
    """Wide and low: a flat slope everywhere."""
    top = (0.0, 0.0, h)
    faces = []
    for j in range(n):
        a = (r * math.cos(2 * math.pi * j / n), r * math.sin(2 * math.pi * j / n), 0.0)
        b = (r * math.cos(2 * math.pi * (j + 1) / n), r * math.sin(2 * math.pi * (j + 1) / n), 0.0)
        faces += [(a, b, top), (b, a, (0.0, 0.0, 0.0))]
    return _flat(faces)


def heights(lay):
    return [h for _, h in lay[1:]]


def stl(tris) -> bytes:
    out = b"\0" * 80 + struct.pack("<I", len(tris) // 9)
    for i in range(0, len(tris), 9):
        out += struct.pack("<12fH", 0, 0, 0, *tris[i : i + 9], 0)
    return out


# --- algorithm -------------------------------------------------------------------------------------


def test_cube_is_coarse_throughout():
    lay, h = adaptive.layers(cube(), 0.5, LIM)
    assert h == 20
    assert lay[0] == (0.0, 0.25)
    assert set(heights(lay)) == {0.32}


def test_sphere_fine_at_the_poles_coarse_at_the_equator():
    lay, h = adaptive.layers(sphere(), 0.5, LIM)
    assert abs(h - 30) < 1e-6
    near_bottom = [hh for z, hh in lay[1:] if z < 2]
    near_middle = [hh for z, hh in lay[1:] if 13 < z < 17]
    near_top = [hh for z, hh in lay[1:] if z > 28]
    assert max(near_bottom) < 0.15 and max(near_top) < 0.15
    assert min(near_middle) > 0.3


def test_flat_cone_is_fine():
    lay, _ = adaptive.layers(cone(), 0.5, LIM)
    assert max(heights(lay)) < 0.15


def test_quality_slider_and_limits():
    counts = []
    for q in (0.0, 0.5, 1.0):
        lay, _ = adaptive.layers(sphere(), q, LIM)
        assert all(LIM["min"] - 1e-9 <= x <= LIM["max"] + 1e-9 for x in heights(lay))
        counts.append(len(lay))
    assert counts[0] > counts[1] > counts[2]
    assert adaptive.deviation(0, LIM) == LIM["min"]
    assert adaptive.deviation(0.5, LIM) == LIM["layer"]
    assert adaptive.deviation(1, LIM) == LIM["max"]


def test_layer_ends_on_a_flat_face():
    # two cubes stacked as one mesh: a 20 mm one and a 10 mm one beside it, top face at 10 mm
    lay, _ = adaptive.layers(cube() + cube(10, x=30), 0.5, LIM)
    tops = [z + hh for z, hh in lay]
    assert any(abs(t - 10) < 1e-6 for t in tops)


def test_smoothing_softens_jumps_and_keeps_limits():
    lay, _ = adaptive.layers(sphere(), 0.5, LIM)
    sm = adaptive.smooth(lay, LIM)
    assert sm[0] == lay[0] and [z for z, _ in sm] == [z for z, _ in lay]

    def jump(xs):
        return max(abs(a - b) for a, b in zip(xs, xs[1:]))

    assert jump(heights(sm)) < jump(heights(lay))
    assert all(LIM["min"] <= x <= LIM["max"] for x in heights(sm))
    assert adaptive.smooth(lay[:3], LIM) == lay[:3]  # too few layers


def test_fixed_band_keeps_its_height():
    fixed = [(10.0, 14.0, 0.12)]
    lay, h = adaptive.layers(cube(), 0.5, LIM, fixed)
    inside = [hh for z, hh in lay if 10 <= z < 13.9]
    assert inside and set(inside) == {0.12}
    assert any(abs(z - 10) < 1e-6 for z, _ in lay)  # the band starts on a layer
    sm = adaptive.smooth(lay, LIM, fixed=fixed)
    assert {hh for z, hh in sm if 10 <= z < 13.9} == {0.12}


def test_profile_shape_orca_accepts():
    vals, h = adaptive.compute(sphere(), 0.5, LIM)
    assert vals[:3] == [0.0, 0.25, 0.25]
    assert len(vals) % 2 == 0 and len(vals) >= 6
    assert vals[-2] == h
    zs = vals[0::2]
    assert zs == sorted(zs)
    # an object not higher than the first layer gets none
    assert adaptive.compute(cube(0.2), 0.5, LIM)[0] == []


def test_shared_profile_is_a_prefix_for_every_object():
    a, ha = adaptive.compute(sphere(), 0.5, LIM)
    objs = [
        {"index": 1, "height": ha, "profile": a},
        {"index": 2, "height": 12.345, "profile": None},
        {"index": 3, "height": 40.0, "profile": None},
    ]
    out = adaptive.shared(objs, LIM)
    tall = out[3]
    for o in objs:
        p = out[o["index"]]
        assert p == tall[: len(p)]
        assert abs(p[-2] - o["height"]) < 1e-6
    assert adaptive.at(tall, 35) == LIM["layer"]  # above all adaptive objects: the normal height
    assert adaptive.at(tall, 15) <= adaptive.at(a, 15) + 1e-9


def test_clean_and_limits():
    assert adaptive.clean(None) is None
    assert adaptive.clean({}) == {"quality": 0.5}
    assert adaptive.clean({"quality": 0.25}) == {"quality": 0.25}
    for bad in ({"quality": 2}, {"quality": True}, {"quality": "x"}, [1]):
        with pytest.raises((ValueError, TypeError)):
            adaptive.clean(bad)
    lim = adaptive.limits(
        {
            "min_layer_height": ["0.08", "0.08"],
            "max_layer_height": ["0.32"],
            "layer_height": "0.16",
            "initial_layer_print_height": "0.2",
        }
    )
    assert lim == {"first": 0.2, "layer": 0.16, "min": 0.08, "max": 0.32}
    assert adaptive.limits({"layer_height": "0.5", "max_layer_height": "0.3"})["layer"] == 0.3


def test_clean_parts_takes_adaptive_alone():
    out = scene.clean_parts({"0": {"adaptive": {"quality": 0.4}}}, 1)
    assert out == {0: {"parts": [], "ranges": [], "adaptive": {"quality": 0.4}}}
    with pytest.raises(scene.EditError):
        scene.clean_parts({"0": {"adaptive": {"quality": 7}}}, 1)


# --- the 3MF ---------------------------------------------------------------------------------------


def _mesh_3mf(tmp_path: Path, tris, parts=None) -> Path:
    src = tmp_path / "m.stl"
    src.write_bytes(stl(tris))
    out = tmp_path / "m.3mf"
    edit = [{"src": 0, "m": [1, 0, 0, 0, 1, 0, 0, 0, 1, 100, 100, 0]}]
    scene.write_mesh_3mf(src, out, edit, "M", None, parts)
    return out


def _profiles(path: Path) -> dict[int, list[float]]:
    with zipfile.ZipFile(path) as z:
        text = z.read(adaptive.LAYER_FILE).decode()
    return {int(m[1]): [float(v) for v in m[2].split(";")] for m in re.finditer(r"object_id=(\d+)\|(.*)", text)}


def test_writes_profile_into_the_3mf(tmp_path):
    # a modifier makes the object a group of components with an id other than 1: Orca counts build order
    box = cube(5)
    parts = scene.clean_parts(
        {
            "0": {
                "parts": [{"kind": "modifier", "mesh": _pack(box), "settings": {"wall_loops": 3}}],
                "adaptive": {"quality": 0.5},
            }
        },
        1,
    )
    inp = _mesh_3mf(tmp_path, sphere(), parts)
    objs = adaptive.object_meshes(inp)
    assert len(objs) == 1 and objs[0]["oid"] != "1"
    assert abs(objs[0]["heights"][0] - 30) < 1e-3  # the modifier doesn't count
    info = adaptive.apply(inp, {objs[0]["oid"]: {"quality": 0.5}}, LIM, False, tmp_path)
    prof = _profiles(inp)[1]
    assert prof[:3] == [0.0, 0.25, 0.25]
    assert abs(prof[-2] - objs[0]["heights"][0]) < 1e-5
    assert info["objects"][0]["profile"] and (tmp_path / adaptive.INFO_FILE).exists()


def test_keeps_the_files_own_profile_of_other_objects(tmp_path):
    inp = _mesh_3mf(tmp_path, cube())
    with zipfile.ZipFile(inp, "a") as z:
        z.writestr(adaptive.LAYER_FILE, "object_id=1|0;0.2;20;0.2\nobject_id=7|0;0.3;5;0.3\n")
    tmp = tmp_path / "x.3mf"
    adaptive.write_profiles(inp, tmp, {1: [0, 0.25, 0.25, 0.32, 20, 0.32]}, drop={1})
    got = _profiles(tmp)
    assert got[1][-2] == 20 and got[7] == [0, 0.3, 5, 0.3]
    with zipfile.ZipFile(tmp) as z:
        assert z.namelist().count(adaptive.LAYER_FILE) == 1


def test_copies_of_different_height_are_skipped(tmp_path):
    src = tmp_path / "m.stl"
    src.write_bytes(stl(cube()))
    out = tmp_path / "m.3mf"
    edit = [
        {"src": 0, "m": [1, 0, 0, 0, 1, 0, 0, 0, 1, 50, 50, 0]},
        {"src": 0, "m": [1, 0, 0, 0, 1, 0, 0, 0, 2, 150, 150, 0]},  # twice as high
    ]
    scene.write_mesh_3mf(src, out, edit, "M")
    info = adaptive.apply(out, {"1": {"quality": 0.5}}, LIM, False, tmp_path)
    assert info["skipped"] == [{"oid": "1", "reason": "copies"}]
    with zipfile.ZipFile(out) as z:
        assert adaptive.LAYER_FILE not in z.namelist()


def test_share_written_after_a_prime_tower_refusal(tmp_path):
    inp = _mesh_3mf(tmp_path, sphere())
    adaptive.apply(inp, {"1": {"quality": 0.5}}, LIM, False, tmp_path)
    assert not adaptive.share_written(inp, tmp_path)  # one object: nothing to share


def _pack(tris) -> str:
    import base64
    import gzip

    return base64.b64encode(gzip.compress(struct.pack(f"<{len(tris)}f", *tris))).decode()


# --- API and Orca -----------------------------------------------------------------------------------


@needs_profiles
def test_preview_api(client, admin, lib):  # noqa: F811
    pid = _printer("snapmaker_u1", "moonraker")
    r = client.post("/api/files", files={"file": ("ball.stl", stl(sphere()), "model/stl")})
    assert r.status_code == 200, r.text
    fid = r.json()["id"]
    edit = [{"src": 0, "m": [1, 0, 0, 0, 1, 0, 0, 0, 1, 135, 135, 0]}]
    body = {"file_id": fid, "printer_id": pid, "edit": edit, "parts": {"0": {"adaptive": {"quality": 0.5}}}}
    r = client.post("/api/slices/adaptive", json=body)
    assert r.status_code == 200, r.text
    d = r.json()
    o = d["objects"]["0"]
    assert abs(o["height"] - 30) < 1e-3 and o["profile"][-2] == o["height"]
    assert d["limits"]["min"] < d["limits"]["layer"] < d["limits"]["max"]
    assert d["shared"] is False
    # without adaptive: nothing
    r = client.post("/api/slices/adaptive", json={**body, "parts": None})
    assert r.status_code == 200 and r.json() == {"objects": {}}
    # nothing stored
    assert client.get("/api/slices").status_code in (200, 405)


def _zs(workdir: Path) -> list[float]:
    with zipfile.ZipFile(workdir / "result.gcode.3mf") as z:
        text = z.read("Metadata/plate_1.gcode").decode(errors="ignore")
    return [float(x) for x in re.findall(r"^;Z:([\d.]+)", text, re.M)]


@pytest.mark.skipif(not APP_ORCA.exists() or not APP_PROFILES.is_dir(), reason="Orca missing")
def test_orca_slices_with_the_profile(tmp_path, monkeypatch, lib):  # noqa: F811
    monkeypatch.setattr(config, "ORCA_BIN", str(APP_ORCA))
    src = tmp_path / "ball.stl"
    src.write_bytes(stl(sphere()))
    edit = [{"src": 0, "m": [1, 0, 0, 0, 1, 0, 0, 0, 1, 135, 135, 0]}]
    out = {}
    for name, ad in (("off", None), ("on", {"quality": 0.5})):
        w = tmp_path / name
        w.mkdir()
        parts = scene.clean_parts({"0": {"adaptive": ad}}, 1) if ad else None
        job = slicer.SliceJob(src, "ball.stl", "snapmaker_u1", w, edit=edit, parts=parts)
        asyncio.run(slicer.run(job))
        out[name] = _zs(w)
    steps_off = {round(b - a, 3) for a, b in zip(out["off"], out["off"][1:])}
    steps_on = [round(b - a, 3) for a, b in zip(out["on"], out["on"][1:])]
    assert steps_off == {0.2}
    assert len(out["on"]) != len(out["off"])
    assert min(steps_on) < 0.12 and max(steps_on) > 0.28  # fine at the poles, coarse at the equator
