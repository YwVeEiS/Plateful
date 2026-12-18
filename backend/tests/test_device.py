"""Slicing on the device: package from the server, run in the built-in backend, result back."""

import asyncio
import io
import json
import zipfile

import pytest
from fastapi import HTTPException

from app import config
from app.engine import device, slicer


def _zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return buf.getvalue()


def test_runner_accept(tmp_path):
    w = tmp_path / "42"
    w.mkdir()
    (w / "machine.json").write_text("{}")
    (w / "input.3mf").write_bytes(b"x")
    (w / "command.txt").write_text("geheim")
    job = slicer.SliceJob(source=w / "input.3mf", source_name="a.3mf", model_id="snapmaker_u1", workdir=w, plate=2)
    cmd = [
        "/opt/orca",
        "--slice",
        "0",
        "--outputdir",
        str(w),
        "--load-settings",
        str(w / "machine.json"),
        str(w / "input.3mf"),
    ]
    states = []

    async def set_slice(sid, **kw):
        states.append((sid, kw))

    async def main():
        task = asyncio.create_task(device.runner(set_slice)(job, cmd))
        await asyncio.sleep(0.01)
        assert device.waiting(w)
        spec = json.loads((w / "device.json").read_text())
        assert spec["plate"] == 2 and str(w) not in json.dumps(spec) and "{W}/input.3mf" in spec["args"]
        names = zipfile.ZipFile(io.BytesIO(device.job_zip(w))).namelist()
        assert "command.txt" not in names and "input.3mf" in names and "device.json" in names
        with pytest.raises(HTTPException):
            device.accept(w, _zip({"../evil": "x", "device-result.json": "{}"}))
        device.accept(
            w,
            _zip(
                {
                    "result.gcode.3mf": "g",
                    "device-result.json": json.dumps({"code": 0, "log": "ok", "slice": "2", "secs": 1.5}),
                }
            ),
        )
        return await task

    code, log, final, secs = asyncio.run(main())
    assert (code, log, secs) == (0, "ok", 1.5)
    assert final[2] == "2" and final[0] == "/opt/orca"
    assert (w / "result.gcode.3mf").read_text() == "g"
    assert states == [(42, {"status": "device"})]
    assert not device.waiting(w)


def test_device_endpoint(client, tmp_path, monkeypatch):
    orca = tmp_path / "orca.sh"
    orca.write_text(
        '#!/bin/sh\nfor a; do last="$a"; done\ncd "$(dirname "$last")" && printf gcode > result.gcode.3mf\n'
    )
    orca.chmod(0o755)
    monkeypatch.setattr(config, "ORCA_BIN", str(orca))
    monkeypatch.setattr(config, "LOCAL_KEY", "k" * 32)
    pkg = _zip(
        {
            "device.json": json.dumps({"args": ["--slice", "0", "--outputdir", "{W}", "{W}/input.3mf"], "plate": 1}),
            "input.3mf": "x",
        }
    )
    h = {"host": "127.0.0.1:38321", "origin": "https://plateful.example"}
    r = client.post("/api/device/slice", content=pkg, headers={**h, "x-plateful-device": "falsch"})
    assert r.status_code == 403
    r = client.options("/api/device/slice", headers=h)
    assert r.status_code == 204 and r.headers["access-control-allow-origin"] == "https://plateful.example"
    r = client.post("/api/device/slice", content=pkg, headers={**h, "x-plateful-device": device.device_key()})
    assert r.status_code == 200, r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.read("result.gcode.3mf") == b"gcode"
    assert json.loads(z.read("device-result.json"))["code"] == 0
    assert r.headers["access-control-allow-origin"] == "https://plateful.example"


def test_args_checked():
    ok = [
        "--slice",
        "0",
        "--outputdir",
        "{W}",
        "--export-3mf",
        "result.gcode.3mf",
        "--allow-newer-file",
        "--load-settings",
        "{W}/machine.json;{W}/process.json",
        "--load-filaments",
        "{W}/filament_1.json",
        "{W}/input.3mf",
    ]
    assert device._args_ok(ok)
    assert device._args_ok(
        ["--slice", "2", "--outputdir", "{W}", "--orient", "1", "--arrange", "1", "{W}/Teil (2).stl"]
    )
    for bad in (
        ok[:3] + ["/tmp"] + ok[4:],  # output elsewhere
        ok[:-1] + ["{W}/../x.3mf"],  # out of the folder
        ok[:-1] + ["/etc/passwd"],
        ok[:8] + ["/Users/x/a.json"] + ok[9:],  # profile from outside
        ok[:-1] + ["--datadir", "{W}", "{W}/input.3mf"],  # unknown switch
        ["--slice", "0"],
    ):
        assert not device._args_ok(bad), bad


def test_device_endpoint_prefix_and_app_key(client, tmp_path, monkeypatch):
    """Android starts Orca through a loader (ORCA_PREFIX); the desktop app sends the start key."""
    orca = tmp_path / "orca.sh"
    orca.write_text('for a; do last="$a"; done\ncd "$(dirname "$last")" && printf gcode > result.gcode.3mf\n')
    monkeypatch.setattr(config, "ORCA_BIN", str(orca))
    monkeypatch.setattr(config, "ORCA_PREFIX", ["/bin/sh"])
    monkeypatch.setattr(config, "LOCAL_KEY", "k" * 32)
    pkg = _zip(
        {
            "device.json": json.dumps({"args": ["--slice", "0", "--outputdir", "{W}", "{W}/input.3mf"], "plate": 1}),
            "input.3mf": "x",
        }
    )
    r = client.post("/api/device/slice", content=pkg, headers={"host": "127.0.0.1:38321", "x-plateful-local": "k" * 32})
    assert r.status_code == 200, r.text
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.read("result.gcode.3mf") == b"gcode"
    assert json.loads(z.read("device-result.json"))["slice"] == "0"


def test_runner_with_prefix(tmp_path):
    w = tmp_path / "7"
    w.mkdir()
    job = slicer.SliceJob(source=w / "in.stl", source_name="a.stl", model_id="snapmaker_u1", workdir=w, plate=1)
    cmd = ["/lib/ld.so", "--library-path", "/x", "/opt/orca", "--slice", "0", "--outputdir", str(w), str(w / "in.stl")]

    async def set_slice(sid, **kw):
        pass

    async def main():
        task = asyncio.create_task(device.runner(set_slice)(job, cmd))
        await asyncio.sleep(0.01)
        assert json.loads((w / "device.json").read_text())["args"][0] == "--slice"
        device.accept(w, _zip({"device-result.json": json.dumps({"code": 0, "slice": "1"})}))
        return await task

    final = asyncio.run(main())[2]
    assert final[:6] == ["/lib/ld.so", "--library-path", "/x", "/opt/orca", "--slice", "1"]


def test_device_errors_keep_cors(client, tmp_path, monkeypatch):
    """Errors carry the CORS headers too, otherwise the page only sees a network error."""
    orca = tmp_path / "orca.sh"
    orca.write_text("")
    monkeypatch.setattr(config, "ORCA_BIN", str(orca))
    monkeypatch.setattr(config, "ORCA_PREFIX", [str(tmp_path / "fehlt")])
    monkeypatch.setattr(config, "LOCAL_KEY", "k" * 32)
    h = {"host": "127.0.0.1:38321", "origin": "https://plateful.example", "x-plateful-device": device.device_key()}
    r = client.post("/api/device/slice", content=b"kein zip", headers=h)
    assert r.status_code == 400 and r.json()["detail"]["code"] == "device_zip_invalid"
    assert r.headers["access-control-allow-origin"] == "https://plateful.example"
    pkg = _zip(
        {
            "device.json": json.dumps({"args": ["--slice", "0", "--outputdir", "{W}", "{W}/input.3mf"], "plate": 1}),
            "input.3mf": "x",
        }
    )
    r = client.post("/api/device/slice", content=pkg, headers=h)
    assert r.status_code == 500 and r.json()["detail"]["code"]
    assert r.headers["access-control-allow-origin"] == "https://plateful.example"


def test_layers_gcode_from_result(tmp_path):
    """Sliced on the device: no plate_N.gcode in the folder, the layer preview takes it from the result."""
    from app import printing

    res = tmp_path / "result.gcode.3mf"
    with zipfile.ZipFile(res, "w") as z:
        z.writestr("Metadata/plate_2.gcode", "; layer\nG1 X1 Y1 Z0.2 E1\n")
    dest = tmp_path / "plate_2.gcode"
    assert printing._gcode_from_3mf(res, 2, dest)
    assert dest.read_text().startswith("; layer")
    assert not printing._gcode_from_3mf(res, 1, tmp_path / "plate_1.gcode")
    assert not printing._gcode_from_3mf(tmp_path / "fehlt.3mf", 1, tmp_path / "x.gcode")


# --- Reuse: lean package, the device takes the meshes from its cache ------------------------------------


def _mesh_3mf(path, build: str, n: int = 6000):
    """3MF like scene.write_mesh_3mf: one big mesh object, then the build items (the placement)."""
    import random

    rnd = random.Random(1)
    verts = "".join(f'<vertex x="{rnd.random():.6f}" y="{rnd.random():.6f}" z="{rnd.random():.6f}"/>' for _ in range(n))
    model = (
        f'<?xml version="1.0"?><model><resources><object id="1" type="model"><mesh><vertices>{verts}'
        f"</vertices></mesh></object></resources><build>{build}</build></model>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("3D/3dmodel.model", model)
        z.writestr("Metadata/thumb.png", random.Random(2).randbytes(100_000))  # not XML: one piece
    return {i.filename: z.read(i) for z in [zipfile.ZipFile(path)] for i in z.infolist()}


def _workdir(tmp_path, build='<item objectid="1"/>'):
    w = tmp_path / "slices" / "5"
    w.mkdir(parents=True, exist_ok=True)
    (w / "machine.json").write_text("{}")
    members = _mesh_3mf(w / "input.3mf", build)
    (w / "device.json").write_text(
        json.dumps(
            {
                "args": ["--slice", "0", "--outputdir", "{W}", "--load-settings", "{W}/machine.json", "{W}/input.3mf"],
                "plate": 1,
            }
        )
    )
    return w, members


@pytest.fixture()
def device_app(client, tmp_path, monkeypatch):
    """The app's backend with an "Orca" that sends the input file back as the result."""
    orca = tmp_path / "orca.sh"
    orca.write_text('#!/bin/sh\nfor a; do last="$a"; done\ncd "$(dirname "$last")" && cp "$last" result.gcode.3mf\n')
    orca.chmod(0o755)
    monkeypatch.setattr(config, "ORCA_BIN", str(orca))
    monkeypatch.setattr(config, "LOCAL_KEY", "k" * 32)

    def slice_(pkg):
        return client.post(
            "/api/device/slice",
            content=pkg,
            headers={"host": "127.0.0.1:38321", "x-plateful-device": device.device_key()},
        )

    return slice_


def _sliced_input(r) -> dict:
    assert r.status_code == 200, r.text
    inner = zipfile.ZipFile(io.BytesIO(zipfile.ZipFile(io.BytesIO(r.content)).read("result.gcode.3mf")))
    return {i.filename: inner.read(i) for i in inner.infolist()}


def test_lean_package_cache_miss(device_app, tmp_path):
    """Fresh device (or an evicted cache): the lean package fails cleanly, the full one works and fills the cache."""
    w, members = _workdir(tmp_path)
    lean, full = device.job_zip_lean(w), device.job_zip(w)
    names = zipfile.ZipFile(io.BytesIO(lean)).namelist()
    assert "input.3mf" not in names and device.REUSE_MANIFEST in names and "machine.json" in names
    # an older app rejects the unknown names before running anything: the web app then sends the full package
    assert not device._JOB_NAMES.match(device.REUSE_MANIFEST)
    r = device_app(lean)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "device_cache_miss"
    assert _sliced_input(device_app(full)) == members
    assert any((tmp_path / "device" / "cache").iterdir())


def test_lean_package_cache_hit(device_app, tmp_path):
    """Same model, new placement: the mesh comes from the cache, the package is a fraction of the full one."""
    w, _ = _workdir(tmp_path)
    device_app(device.job_zip(w))  # first slice: full package
    w, members = _workdir(tmp_path, '<item objectid="1" transform="1 0 0 0 1 0 0 0 1 20 30 0"/>')
    lean, full = device.job_zip_lean(w), device.job_zip(w)
    assert len(lean) * 10 < len(full), (len(lean), len(full))
    assert _sliced_input(device_app(lean)) == members  # rebuilt byte for byte (member contents)
    assert not list((tmp_path / "device").glob("*/*.piece"))


def test_lean_package_raw_mesh(device_app, tmp_path):
    w = tmp_path / "slices" / "6"
    w.mkdir(parents=True)
    import random

    stl = random.Random(3).randbytes(200_000)
    (w / "Teil.stl").write_bytes(stl)
    (w / "device.json").write_text(
        json.dumps({"args": ["--slice", "0", "--outputdir", "{W}", "{W}/Teil.stl"], "plate": 1})
    )
    assert device_app(device.job_zip_lean(w)).status_code == 409
    device_app(device.job_zip(w))
    r = device_app(device.job_zip_lean(w))
    assert r.status_code == 200 and zipfile.ZipFile(io.BytesIO(r.content)).read("result.gcode.3mf") == stl


def test_lean_manifest_checked(device_app, tmp_path):
    sha = "a" * 64
    base = {
        "device.json": json.dumps({"args": ["--slice", "0", "--outputdir", "{W}", "{W}/input.3mf"], "plate": 1}),
        f"{sha}.piece": "x",
    }
    for files in (
        [{"name": "../x.3mf", "pieces": [sha]}],
        [{"name": "input.3mf", "members": [{"name": "../../evil", "pieces": [sha]}]}],
        [{"name": "input.3mf", "pieces": ["../" + sha]}],
        "kaputt",
    ):
        r = device_app(_zip({**base, device.REUSE_MANIFEST: json.dumps({"v": 1, "files": files})}))
        assert r.status_code == 400 and r.json()["detail"]["code"] == "device_zip_invalid", files


def test_cache_prune(tmp_path):
    import os

    for i, size in enumerate((10, 20, 30)):
        p = tmp_path / f"p{i}"
        p.write_bytes(b"x" * size)
        os.utime(p, (i, i))
    device._cache_prune(tmp_path, limit=50)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["p1", "p2"]


def test_lean_endpoint_needs_login(client):
    assert client.get("/api/slices/1/device-job-lean").status_code == 401
