"""How long a slice took: stored with the result (`duration`), plates from the same run marked `cached`."""

import asyncio
import json
import time

from app import config, db, printing
from app.engine import slicer

from .test_library import _upload


def _slices(file_id: int, n: int) -> list[int]:
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('U1', 'snapmaker_u1', 'moonraker', 'x')"
        ).lastrowid
        ids = [
            conn.execute(
                "INSERT INTO slices(file_id, user_id, printer_id, model) VALUES (?, 1, ?, 'snapmaker_u1')",
                (file_id, pid),
            ).lastrowid
            for _ in range(n)
        ]
        conn.commit()
        return ids
    finally:
        conn.close()


def _job(sid: int) -> slicer.SliceJob:
    return slicer.SliceJob(
        source=config.FILES_DIR / "x.3mf",
        source_name="x.3mf",
        model_id="snapmaker_u1",
        workdir=config.SLICES_DIR / str(sid),
        plate=1,
    )


def test_duration_stored_and_served(client, admin, monkeypatch):
    f = _upload(client, "Becher.stl")
    sid, extra, more = _slices(f["id"], 3)

    async def fake_run(job, on_state=None, runner=None):
        if on_state:
            await on_state("slicing")
        await asyncio.sleep(0.25)  # Orca at work
        return {"output": "print.gcode", "seconds": 600, "slice_seconds": 0.2}

    monkeypatch.setattr(slicer, "run", fake_run)
    monkeypatch.setattr(slicer, "collect_other", lambda job, plate, workdir: {"output": "print.gcode", "plate": plate})
    monkeypatch.setattr(printing.slices, "run_then", lambda sid: asyncio.sleep(0))
    t0 = time.monotonic()
    asyncio.run(printing._run_slice(sid, _job(sid), [(extra, 2)], [(more, _job(more))]))
    total = time.monotonic() - t0

    s = client.get(f"/api/slices/{sid}").json()
    assert s["status"] == "done"
    assert 0.2 <= s["result"]["duration"] <= total + 0.1
    assert "cached" not in s["result"]
    # further plate from the same run: no slicing of its own
    e = client.get(f"/api/slices/{extra}").json()
    assert e["status"] == "done" and e["result"]["cached"] is True and "duration" not in e["result"]
    # further arrangement with a run of its own: counted from the start of the whole job
    m = client.get(f"/api/slices/{more}").json()
    assert m["status"] == "done" and s["result"]["duration"] + 0.2 <= m["result"]["duration"] <= total + 0.1
    # stays with the slice (opened again later)
    conn = db.connect()
    try:
        stored = json.loads(conn.execute("SELECT result FROM slices WHERE id = ?", (sid,)).fetchone()[0])
    finally:
        conn.close()
    assert stored["duration"] == s["result"]["duration"]


def test_failed_slice_has_no_duration(client, admin, monkeypatch):
    f = _upload(client, "Becher.stl")
    (sid,) = _slices(f["id"], 1)

    async def fake_run(job, on_state=None, runner=None):
        raise slicer.SliceError("too_big")

    monkeypatch.setattr(slicer, "run", fake_run)
    asyncio.run(printing._run_slice(sid, _job(sid)))
    s = client.get(f"/api/slices/{sid}").json()
    assert s["status"] == "failed" and s["result"] == {}
