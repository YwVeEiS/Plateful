"""Zeitraffer: Liste, bereitstellen (laden, AVI umwandeln), Video, Vorschaubild, löschen."""
import shutil
import subprocess
import time

import pytest

from app import db, timelapse
from app.printers.base import PrinterError
from app.printers.manager import manager


class FakeAdapter:
    state = {"status": "idle", "tools": []}

    def __init__(self, files):
        self.files = files  # Name → Bytes
        self.deleted = []

    def camera(self):
        return None

    async def timelapses(self):
        return [{"name": n, "size": len(b), "modified": 1000 + i, "thumb": n.rsplit(".", 1)[0] + ".jpg"}
                for i, (n, b) in enumerate(self.files.items())]

    async def timelapse_fetch(self, name, dest):
        if name not in self.files:
            raise PrinterError("timelapse_not_found")
        dest.write_bytes(self.files[name])

    async def timelapse_thumb(self, thumb):
        return b"\xff\xd8jpg"

    async def timelapse_delete(self, name, thumb):
        self.deleted.append((name, thumb))
        self.files.pop(name)


@pytest.fixture()
def printer(client, admin):
    conn = db.connect()
    try:
        pid = conn.execute("INSERT INTO printers(name, model, protocol, host) VALUES ('P', 'm', 'bambu', 'x')").lastrowid
        conn.commit()
    finally:
        conn.close()
    timelapse._lists.clear()
    yield pid
    manager.adapters.pop(pid, None)


def _wait_ready(client, pid, name):
    for _ in range(200):
        r = client.post(f"/api/printers/{pid}/timelapses/prepare", params={"name": name}).json()
        if r["status"] in ("ready", "failed"):
            return r
        time.sleep(0.05)
    raise AssertionError("nicht fertig")


def test_mp4_list_prepare_video_delete(client, printer):
    a = FakeAdapter({"egg_PLA.mp4": b"MP4DATA" * 100})
    manager.adapters[printer] = a
    items = client.get(f"/api/printers/{printer}/timelapses").json()["timelapses"]
    assert items[0]["name"] == "egg_PLA.mp4" and not items[0]["ready"] and not items[0]["convert"]
    r = _wait_ready(client, printer, "egg_PLA.mp4")
    assert r["status"] == "ready"
    v = client.get(r["url"])
    assert v.status_code == 200 and v.content == b"MP4DATA" * 100 and v.headers["content-type"] == "video/mp4"
    part = client.get(r["url"], headers={"Range": "bytes=0-6"})
    assert part.status_code == 206 and part.content == b"MP4DATA"
    assert client.get(f"/api/printers/{printer}/timelapses/thumb", params={"name": "egg_PLA.mp4"}).content == b"\xff\xd8jpg"
    assert client.get(f"/api/printers/{printer}/timelapses/video", params={"name": "../x"}).status_code == 404
    assert client.delete(f"/api/printers/{printer}/timelapses", params={"name": "egg_PLA.mp4"}).json()["ok"]
    assert a.deleted == [("egg_PLA.mp4", "egg_PLA.jpg")]
    assert client.get(r["url"]).status_code == 404


def test_unknown_name(client, printer):
    manager.adapters[printer] = FakeAdapter({})
    assert client.post(f"/api/printers/{printer}/timelapses/prepare", params={"name": "nope.mp4"}).status_code == 404


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg fehlt")
def test_avi_is_converted(client, printer, tmp_path):
    avi = tmp_path / "in.avi"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=5", "-t", "1",
                    "-c:v", "mjpeg", str(avi)], check=True)
    manager.adapters[printer] = FakeAdapter({"video_2026-11-28_16-47-00.avi": avi.read_bytes()})
    r = _wait_ready(client, printer, "video_2026-11-28_16-47-00.avi")
    assert r["status"] == "ready", r
    v = client.get(r["url"] + "&download=1")
    assert v.content[4:8] == b"ftyp" and "video_2026-11-28_16-47-00.mp4" in v.headers["content-disposition"]
