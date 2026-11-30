"""Slicen auf dem Gerät: Paket vom Server, Lauf im eingebauten Backend, Ergebnis zurück."""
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
    cmd = ["/opt/orca", "--slice", "0", "--outputdir", str(w), "--load-settings", str(w / "machine.json"), str(w / "input.3mf")]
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
        device.accept(w, _zip({"result.gcode.3mf": "g", "device-result.json": json.dumps(
            {"code": 0, "log": "ok", "slice": "2", "secs": 1.5})}))
        return await task

    code, log, final, secs = asyncio.run(main())
    assert (code, log, secs) == (0, "ok", 1.5)
    assert final[2] == "2" and final[0] == "/opt/orca"
    assert (w / "result.gcode.3mf").read_text() == "g"
    assert states == [(42, {"status": "device"})]
    assert not device.waiting(w)


def test_device_endpoint(client, tmp_path, monkeypatch):
    orca = tmp_path / "orca.sh"
    orca.write_text('#!/bin/sh\nfor a; do last="$a"; done\ncd "$(dirname "$last")" && printf gcode > result.gcode.3mf\n')
    orca.chmod(0o755)
    monkeypatch.setattr(config, "ORCA_BIN", str(orca))
    monkeypatch.setattr(config, "LOCAL_KEY", "k" * 32)
    pkg = _zip({"device.json": json.dumps({"args": ["--slice", "0", "--outputdir", "{W}", "{W}/input.3mf"], "plate": 1}),
                "input.3mf": "x"})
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
    ok = ["--slice", "0", "--outputdir", "{W}", "--export-3mf", "result.gcode.3mf", "--allow-newer-file",
          "--load-settings", "{W}/machine.json;{W}/process.json", "--load-filaments", "{W}/filament_1.json",
          "{W}/input.3mf"]
    assert device._args_ok(ok)
    assert device._args_ok(["--slice", "2", "--outputdir", "{W}", "--orient", "1", "--arrange", "1", "{W}/Teil (2).stl"])
    for bad in (
        ok[:3] + ["/tmp"] + ok[4:],                       # Ausgabe woanders
        ok[:-1] + ["{W}/../x.3mf"],                       # aus dem Ordner heraus
        ok[:-1] + ["/etc/passwd"],
        ok[:8] + ["/Users/x/a.json"] + ok[9:],            # Profil von außerhalb
        ok[:-1] + ["--datadir", "{W}", "{W}/input.3mf"],  # unbekannter Schalter
        ["--slice", "0"],
    ):
        assert not device._args_ok(bad), bad


def test_device_endpoint_prefix_and_app_key(client, tmp_path, monkeypatch):
    """Android startet Orca über einen Loader (ORCA_PREFIX); die Desktop-App schickt den Startschlüssel."""
    orca = tmp_path / "orca.sh"
    orca.write_text('for a; do last="$a"; done\ncd "$(dirname "$last")" && printf gcode > result.gcode.3mf\n')
    monkeypatch.setattr(config, "ORCA_BIN", str(orca))
    monkeypatch.setattr(config, "ORCA_PREFIX", ["/bin/sh"])
    monkeypatch.setattr(config, "LOCAL_KEY", "k" * 32)
    pkg = _zip({"device.json": json.dumps({"args": ["--slice", "0", "--outputdir", "{W}", "{W}/input.3mf"], "plate": 1}),
                "input.3mf": "x"})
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
    """Auch Fehler tragen die CORS-Kopfzeilen, sonst sieht die Seite nur einen Netzwerkfehler."""
    orca = tmp_path / "orca.sh"
    orca.write_text("")
    monkeypatch.setattr(config, "ORCA_BIN", str(orca))
    monkeypatch.setattr(config, "ORCA_PREFIX", [str(tmp_path / "fehlt")])
    monkeypatch.setattr(config, "LOCAL_KEY", "k" * 32)
    h = {"host": "127.0.0.1:38321", "origin": "https://plateful.example", "x-plateful-device": device.device_key()}
    r = client.post("/api/device/slice", content=b"kein zip", headers=h)
    assert r.status_code == 400 and r.json()["detail"]["code"] == "device_zip_invalid"
    assert r.headers["access-control-allow-origin"] == "https://plateful.example"
    pkg = _zip({"device.json": json.dumps({"args": ["--slice", "0", "--outputdir", "{W}", "{W}/input.3mf"], "plate": 1}),
                "input.3mf": "x"})
    r = client.post("/api/device/slice", content=pkg, headers=h)
    assert r.status_code == 500 and r.json()["detail"]["code"]
    assert r.headers["access-control-allow-origin"] == "https://plateful.example"


def test_layers_gcode_from_result(tmp_path):
    """Auf dem Gerät gesliced: kein plate_N.gcode im Ordner, die Schichtvorschau holt ihn aus dem Ergebnis."""
    from app import printing
    res = tmp_path / "result.gcode.3mf"
    with zipfile.ZipFile(res, "w") as z:
        z.writestr("Metadata/plate_2.gcode", "; layer\nG1 X1 Y1 Z0.2 E1\n")
    dest = tmp_path / "plate_2.gcode"
    assert printing._gcode_from_3mf(res, 2, dest)
    assert dest.read_text().startswith("; layer")
    assert not printing._gcode_from_3mf(res, 1, tmp_path / "plate_1.gcode")
    assert not printing._gcode_from_3mf(tmp_path / "fehlt.3mf", 1, tmp_path / "x.gcode")
