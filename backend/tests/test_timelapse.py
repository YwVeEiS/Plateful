"""Timelapse: list, prepare (download, convert AVI), video, preview image, delete."""

import shutil
import subprocess
import time

import pytest

from app import db, timelapse
from app.printers.base import PrinterError
from app.printers.manager import manager

from .fakes import ProtocolCaps


class FakeAdapter(ProtocolCaps):
    state = {"status": "idle", "tools": []}

    def __init__(self, files, times=None):
        self.files = files  # Name → Bytes
        self.times = times or {}  # Name → Unix time
        self.deleted = []

    def camera(self):
        return None

    async def timelapses(self):
        return [
            {"name": n, "size": len(b), "modified": self.times.get(n, 1000 + i), "thumb": n.rsplit(".", 1)[0] + ".jpg"}
            for i, (n, b) in enumerate(self.files.items())
        ]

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
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('P', 'm', 'bambu', 'x')"
        ).lastrowid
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
    raise AssertionError("not ready")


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
    assert (
        client.get(f"/api/printers/{printer}/timelapses/thumb", params={"name": "egg_PLA.mp4"}).content
        == b"\xff\xd8jpg"
    )
    assert client.get(f"/api/printers/{printer}/timelapses/video", params={"name": "../x"}).status_code == 404
    assert client.delete(f"/api/printers/{printer}/timelapses", params={"name": "egg_PLA.mp4"}).json()["ok"]
    assert a.deleted == [("egg_PLA.mp4", "egg_PLA.jpg")]
    assert client.get(r["url"]).status_code == 404


def test_unknown_name(client, printer):
    manager.adapters[printer] = FakeAdapter({})
    assert client.post(f"/api/printers/{printer}/timelapses/prepare", params={"name": "nope.mp4"}).status_code == 404


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
def test_avi_is_converted(client, printer, tmp_path):
    avi = tmp_path / "in.avi"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=64x48:rate=5",
            "-t",
            "1",
            "-c:v",
            "mjpeg",
            str(avi),
        ],
        check=True,
    )
    manager.adapters[printer] = FakeAdapter({"video_2026-11-28_16-47-00.avi": avi.read_bytes()})
    r = _wait_ready(client, printer, "video_2026-11-28_16-47-00.avi")
    assert r["status"] == "ready", r
    v = client.get(r["url"] + "&download=1")
    assert v.content[4:8] == b"ftyp" and "video_2026-11-28_16-47-00.mp4" in v.headers["content-disposition"]


# --- Gallery (Feature 11) -----------------------------------------------------------------

import asyncio  # noqa: E402
import json  # noqa: E402

from app import config  # noqa: E402


def _job(
    pid,
    name="Egg",
    remote_file="egg_PLA.gcode",
    options=None,
    started="2026-12-01 10:00:00",
    finished="2026-12-01 11:00:00",
    status="done",
):
    conn = db.connect()
    try:
        uid = conn.execute("SELECT id FROM users LIMIT 1").fetchone()[0]
        fid = conn.execute(
            "INSERT INTO files(user_id, name, ext, size, sha256) VALUES (?, 'f.stl', 'stl', 1, 'x')", (uid,)
        ).lastrowid
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, status) VALUES (?, ?, ?, 'm', 'done')",
            (fid, uid, pid),
        ).lastrowid
        jid = conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, name, status, options, remote_file, started_at, finished_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (sid, pid, name, status, json.dumps(options or {}), remote_file, started, finished),
        ).lastrowid
        conn.commit()
        return jid
    finally:
        conn.close()


def _rows():
    conn = db.connect()
    try:
        return db.rows(conn.execute("SELECT * FROM timelapses ORDER BY id"))
    finally:
        conn.close()


def _ts(s):
    return timelapse._ts(s)


def test_pick_video_by_name_time_and_newest():
    job = {
        "remote_file": "egg_PLA.gcode.3mf",
        "started_at": "2026-12-01 10:00:00",
        "finished_at": "2026-12-01 11:00:00",
    }
    end = _ts("2026-12-01 11:00:00")
    items = [
        {"name": "other_20261201100000.mp4", "modified": end - 60},
        {"name": "egg_PLA_20261201100000.mp4", "modified": end - 3000},
        {"name": "egg_PLA_20261101100000.mp4", "modified": end - 30 * 86400},
    ]
    # U1: name wins, newest of the matching ones
    assert timelapse.pick_video(items, set(), job, end)["name"] == "egg_PLA_20261201100000.mp4"
    assert timelapse.pick_video(items, {"egg_PLA_20261201100000.mp4"}, job, end)["name"] == "egg_PLA_20261101100000.mp4"
    # Bambu: no name match → video time between start and end + 15 min
    bambu = {"remote_file": "plate_1.gcode", "started_at": "2026-12-01 10:00:00", "finished_at": "2026-12-01 11:00:00"}
    items = [
        {"name": "video_a.avi", "modified": end + 3600},
        {"name": "video_b.avi", "modified": end - 1800},
        {"name": "video_c.avi", "modified": end - 5 * 3600},
    ]
    assert timelapse.pick_video(items, set(), bambu, end)["name"] == "video_b.avi"
    # nothing in the window → the newest of the last day
    assert timelapse.pick_video(items, {"video_b.avi"}, bambu, end)["name"] == "video_a.avi"
    # only old videos → none
    assert timelapse.pick_video([{"name": "video_x.avi", "modified": end - 3 * 86400}], set(), bambu, end) is None


def test_title_of():
    assert timelapse.title_of("Egg_PLA_1h25m_20260313152041.mp4") == "Egg PLA 1h25m"
    assert timelapse.title_of("video_2026-11-28_16-47-00.avi") == ""


def test_archive_after_print_u1(client, printer, admin):
    a = FakeAdapter({"old_20261101100000.mp4": b"OLD", "egg_PLA_20261201100000.mp4": b"EGGVIDEO"})
    manager.adapters[printer] = a
    manager.rows[printer] = {"protocol": "moonraker"}
    jid = _job(printer)
    tid = asyncio.run(timelapse.archive_after_print(printer, _ts("2026-12-01 11:00:00")))
    assert tid
    r = _rows()[0]
    assert r["job_id"] == jid and r["name"] == "Egg" and r["remote_name"] == "egg_PLA_20261201100000.mp4"
    assert r["recorded_at"] == "2026-12-01 10:00:00" and r["size"] == 8
    assert (config.DATA_DIR / "timelapses" / "archive" / f"{tid}.mp4").read_bytes() == b"EGGVIDEO"
    g = client.get("/api/timelapses").json()
    assert [x["id"] for x in g["timelapses"]] == [tid] and g["printers"] == [{"id": printer, "name": "P"}]
    item = g["timelapses"][0]
    assert item["printer_name"] == "P" and item["thumb_url"]
    assert client.get(item["video_url"]).content == b"EGGVIDEO"
    assert client.get(item["thumb_url"]).content == b"\xff\xd8jpg"
    assert client.get(f"/api/timelapses?job_id={jid}").json()["timelapses"][0]["id"] == tid
    # the printer list marks it
    lst = client.get(f"/api/printers/{printer}/timelapses?fresh=1").json()["timelapses"]
    assert {x["name"]: x["gallery_id"] for x in lst}["egg_PLA_20261201100000.mp4"] == tid
    # a second run does not copy it again
    assert asyncio.run(timelapse.archive_after_print(printer, _ts("2026-12-01 11:00:00"))) is None
    manager.rows.pop(printer, None)


def test_archive_skips_bambu_without_timelapse(client, printer, admin):
    manager.adapters[printer] = FakeAdapter(
        {"video_2026-12-01_10-00-00.mp4": b"X"}, {"video_2026-12-01_10-00-00.mp4": _ts("2026-12-01 10:05:00")}
    )
    manager.rows[printer] = {"protocol": "bambu"}
    _job(printer, remote_file="plate_1.gcode")
    assert asyncio.run(timelapse.archive_after_print(printer, _ts("2026-12-01 11:00:00"))) is None
    _job(printer, remote_file="plate_2.gcode", options={"timelapse": True}, finished="2026-12-01 11:01:00")
    assert asyncio.run(timelapse.archive_after_print(printer, _ts("2026-12-01 11:01:00")))
    manager.rows.pop(printer, None)


def test_listener_starts_copy(client, printer, admin, monkeypatch):
    calls = []

    async def fake(pid, ended):
        calls.append(pid)

    monkeypatch.setattr(timelapse, "ARCHIVE_DELAY", 0)
    monkeypatch.setattr(timelapse, "archive_after_print", fake)

    async def go():
        await timelapse.on_printer_change(printer, {"status": "printing"}, {"status": "printing"})
        await timelapse.on_printer_change(printer, {"status": "printing"}, {"status": "finished"})
        await asyncio.sleep(0.01)

    asyncio.run(go())
    assert calls == [printer]


def test_favorite_and_prune(client, printer, admin, monkeypatch):
    manager.adapters[printer] = FakeAdapter({"a_1.mp4": b"A" * 10, "b_2.mp4": b"B" * 10, "c_3.mp4": b"C" * 10})
    ids = [
        asyncio.run(timelapse.archive(printer, {"name": n, "modified": 1000}, None))
        for n in ("a_1.mp4", "b_2.mp4", "c_3.mp4")
    ]
    assert client.patch(f"/api/timelapses/{ids[0]}", json={"favorite": True}).json()["favorite"]
    assert [x["id"] for x in client.get("/api/timelapses?favorite=1").json()["timelapses"]] == [ids[0]]
    conn = db.connect()
    conn.execute("UPDATE timelapses SET created_at = '2020-01-01 00:00:00' WHERE id IN (?, ?)", (ids[0], ids[1]))
    conn.commit()
    conn.close()
    assert timelapse.prune_archive() == 1  # b: old, a: favorite stays
    left = {x["id"] for x in client.get("/api/timelapses").json()["timelapses"]}
    assert left == {ids[0], ids[2]}
    assert not (config.DATA_DIR / "timelapses" / "archive" / f"{ids[1]}.mp4").exists()
    # size limit: oldest non-favorite goes, favorite stays
    conn = db.connect()
    db.set_app_settings(conn, {"timelapse_max_gb": 15 / 1024**3})
    conn.commit()
    conn.close()
    assert timelapse.prune_archive() == 1
    assert {x["id"] for x in client.get("/api/timelapses").json()["timelapses"]} == {ids[0]}
    # deleted ones are not copied again by themselves
    assert "b_2.mp4" in timelapse._known(printer)


def test_delete_local_and_remote(client, printer, admin):
    a = FakeAdapter({"a_1.mp4": b"A", "b_2.mp4": b"B"})
    manager.adapters[printer] = a
    ta = asyncio.run(timelapse.archive(printer, {"name": "a_1.mp4", "thumb": "a_1.jpg"}, None))
    tb = asyncio.run(timelapse.archive(printer, {"name": "b_2.mp4", "thumb": "b_2.jpg"}, None))
    assert client.delete(f"/api/timelapses/{ta}").json()["ok"]
    assert a.deleted == [] and "a_1.mp4" in a.files
    assert client.get(f"/api/timelapses/{ta}/video").status_code == 404
    assert client.delete(f"/api/timelapses/{tb}", params={"remote": True}).json()["ok"]
    assert a.deleted == [("b_2.mp4", "b_2.jpg")]
    assert client.get("/api/timelapses").json()["timelapses"] == []


def test_import_by_hand(client, printer, admin):
    manager.adapters[printer] = FakeAdapter({"egg_PLA_20261201100000.mp4": b"EGG"})
    manager.rows[printer] = {"protocol": "moonraker"}
    jid = _job(printer)
    for _ in range(100):
        r = client.post(
            "/api/timelapses/import", json={"printer_id": printer, "name": "egg_PLA_20261201100000.mp4"}
        ).json()
        if r["status"] != "working":
            break
        time.sleep(0.05)
    assert r["status"] == "ready", r
    item = client.get("/api/timelapses").json()["timelapses"][0]
    assert item["id"] == r["id"] and item["job_id"] == jid and item["name"] == "Egg"
    # deleted, then fetched again by hand: same entry comes back
    client.delete(f"/api/timelapses/{r['id']}")
    for _ in range(100):
        r2 = client.post(
            "/api/timelapses/import", json={"printer_id": printer, "name": "egg_PLA_20261201100000.mp4"}
        ).json()
        if r2["status"] != "working":
            break
        time.sleep(0.05)
    assert r2 == {"status": "ready", "id": r["id"]}
    assert client.post("/api/timelapses/import", json={"printer_id": printer, "name": "nope.mp4"}).status_code == 404
    manager.rows.pop(printer, None)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg missing")
def test_archive_avi_with_frame_and_seconds(client, printer, tmp_path):
    avi = tmp_path / "in.avi"
    subprocess.run(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=64x48:rate=5",
            "-t",
            "2",
            "-c:v",
            "mjpeg",
            str(avi),
        ],
        check=True,
    )
    manager.adapters[printer] = FakeAdapter({"video_2026-12-01_10-00-00.avi": avi.read_bytes()})
    tid = asyncio.run(timelapse.archive(printer, {"name": "video_2026-12-01_10-00-00.avi"}, None))
    r = _rows()[0]
    assert r["id"] == tid and r["name"] == "" and 1.5 < r["seconds"] < 2.5 and r["thumb"] == f"{tid}.jpg"
    assert (config.DATA_DIR / "timelapses" / "archive" / f"{tid}.jpg").read_bytes()[:2] == b"\xff\xd8"
