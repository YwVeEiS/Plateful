"""The event loop stays free: uploading and starting a slice of a large 3MF must not block it.

While a handler blocks the loop, the printer status, the camera relay and every other request hang. The test runs
the requests in an event loop in debug mode: asyncio then logs every step of a task (callback) that takes longer
than `slow_callback_duration`, and the test fails on such a step. Rule: a handler is only `async` when it really
waits; heavy file, zip, hashing or CPU work goes into `asyncio.to_thread` (see README, Development).

Against false alarms on slow shared CI runners (steps of 0.1-0.2 s seen there that take < 0.03 s on a Mac):
- Every zip open is slowed down by SLOW_STORAGE, well above LIMIT: a zip opened in a handler blocks the loop by at
  least that much on any machine, while the normal steps keep a wide margin below the limit.
- FastAPI sets up its routes on the first request that passes them (0.02-0.05 s on a Mac, in the loop). That happens
  once per process and is not the app's doing, so one request runs through all routes before measuring.
- A request that blocked the loop is run once more, and only a block that comes back counts (a stall of the runner
  doesn't). Not caught any more: a block that happens only on the first request of a process.
"""

import asyncio
import io
import logging
import os
import random
import time
import zipfile

import httpx
import pytest

from app import db, dispatch, printing
from app.engine import slicer
from app.main import app

LIMIT = 0.25  # seconds a single step of the event loop may take
SLOW_STORAGE = float(os.environ.get("PLATEFUL_LOOP_TEST_SLOW", "0.4"))  # extra seconds to open a zip (> LIMIT)
RECORD = 0.005  # steps from this long on are recorded (to report the longest one)
SIZE_MB = float(os.environ.get("PLATEFUL_LOOP_TEST_MB", "15"))  # size of the synthetic 3MF file (measured with 50)


def big_3mf(path, mb: float) -> None:
    """3MF (deflated like the ones from the slicers) of about `mb` megabytes with one inline mesh."""
    rnd = random.Random(1)
    n = int(mb * 1024 * 1024 * 4.4 / 2 / 60)  # about 60 bytes per vertex and per triangle line, packed to ~23 %
    verts = "".join(
        f'<vertex x="{rnd.uniform(0, 50):.5f}" y="{rnd.uniform(0, 50):.5f}" z="{rnd.uniform(0, 50):.5f}"/>'
        for _ in range(n)
    )
    tris = "".join(f'<triangle v1="{i}" v2="{(i + 1) % n}" v3="{(i + 2) % n}"/>' for i in range(n))
    model = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
        f'<resources><object id="1" type="model"><mesh><vertices>{verts}</vertices>'
        f"<triangles>{tris}</triangles></mesh></object></resources>"
        '<build><item objectid="1" transform="1 0 0 0 1 0 0 0 1 100 100 0"/></build></model>'
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        z.writestr("3D/3dmodel.model", model)


class SlowSteps(logging.Handler):
    """Collects the 'Executing <handle> took 0.123 seconds' warnings of asyncio's debug mode."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.steps: list[tuple[float, str]] = []

    def emit(self, record):
        if record.getMessage().startswith("Executing ") and len(record.args or ()) == 2:
            self.steps.append((float(record.args[1]), str(record.args[0])[:300]))

    @property
    def longest(self) -> float:
        return max((s for s, _ in self.steps), default=0.0)


@pytest.fixture()
def watch_loop():
    """run(coro_fn): runs it in an event loop in debug mode and returns the slow steps (longest first)."""
    handler = SlowSteps()
    log = logging.getLogger("asyncio")
    log.addHandler(handler)

    def run(coro_fn):
        async def main():
            asyncio.get_running_loop().slow_callback_duration = RECORD
            return await coro_fn()

        handler.steps = []
        result = asyncio.run(main(), debug=True)
        return result, sorted(handler.steps, reverse=True)

    try:
        yield run
    finally:
        log.removeHandler(handler)


def _asgi(client) -> httpx.AsyncClient:
    """Requests to the app in the current event loop (the TestClient runs it in a loop of its own)."""
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        headers={"X-Plateful": "1"},
        cookies=dict(client.cookies),
        timeout=120,
    )


def _printer() -> int:
    conn = db.connect()
    try:
        return conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('U1', 'snapmaker_u1', 'moonraker', 'x')"
        ).lastrowid
    finally:
        conn.close()


def test_big_3mf_upload_and_slice_start_keep_loop_free(client, admin, monkeypatch, tmp_path, watch_loop):
    src = tmp_path / "big.3mf"
    big_3mf(src, SIZE_MB)
    pid = _printer()
    started = []

    async def fake_run(job, on_state=None, runner=None):
        started.append(job)
        return {"output": "print.gcode", "seconds": 60}

    monkeypatch.setattr(slicer, "run", fake_run)  # Orca itself is a subprocess: not part of this test
    monkeypatch.setattr(
        printing.slices, "filament_choice", lambda model_id, tools, mapping, wanted: (["PLA"] * len(wanted), [])
    )
    monkeypatch.setattr(printing.slices, "run_then", lambda sid: asyncio.sleep(0))
    monkeypatch.setattr(dispatch, "enabled", False)  # the queue itself is not part of this test
    # slow storage (SD card, SMB share): opening a zip takes a while. A zip opened in the event loop then shows
    # up as a blocked step even on a fast machine with a small file.
    real_init = zipfile.ZipFile.__init__

    def slow_init(self, *a, **kw):
        time.sleep(SLOW_STORAGE)
        real_init(self, *a, **kw)

    monkeypatch.setattr(zipfile.ZipFile, "__init__", slow_init)

    edit = [{"src": 0, "m": [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]}]

    uploads = []

    async def upload():
        uploads.append(1)  # a new name each time: the same file under the same name is not stored again
        async with _asgi(client) as c, asyncio.timeout(120):
            with open(src, "rb") as fh:
                r = await c.post("/api/files", files={"file": (f"big{len(uploads)}.3mf", fh, "model/3mf")})
            assert r.status_code == 200, r.text
            return r.json()["id"]

    async def slice_start():
        async with _asgi(client) as c:
            r = await c.post("/api/slices", json={"file_id": fid, "printer_id": pid, "mapping": [0], "edit": edit})
            assert r.status_code == 200, r.text
            sid = r.json()["id"]
            for _ in range(500):  # let the background slice task finish
                if not printing._slice_tasks.get(sid):
                    break
                await asyncio.sleep(0.01)
            return sid

    async def order():
        async with _asgi(client) as c:
            r = await c.post("/api/orders", json={"file_id": fid, "edit": edit})
            assert r.status_code == 201, r.text

    def measured(coro_fn):
        """watch_loop, run a second time when a step took too long: only a block that repeats is the app's."""
        result, steps = watch_loop(coro_fn)
        if steps and steps[0][0] > LIMIT:
            print(f"\n{coro_fn.__name__}: step of {steps[0][0]:.3f} s, running it again")  # noqa: T201
            result, steps = watch_loop(coro_fn)
        return result, steps

    # FastAPI's one-time route setup, outside the measurement: an unknown path runs through all routes
    assert client.get("/api/loop-test-warm-up").status_code == 404
    mb = src.stat().st_size / 1e6
    fid, up_steps = measured(upload)
    sid, slice_steps = measured(slice_start)
    assert started and started[-1].workdir.name == str(sid)
    _, order_steps = measured(order)
    slow = []
    for what, steps in (("upload", up_steps), ("slice start", slice_steps), ("queue order", order_steps)):
        print(f"\n{what} ({mb:.0f} MB 3MF): longest event-loop step {steps[0][0] if steps else 0:.3f} s")  # noqa: T201
        slow += [s for s in steps if s[0] > LIMIT]
    assert not slow, f"event loop blocked: {slow[:3]}"


def _off_loop():
    with pytest.raises(RuntimeError):  # no running event loop: we are in a worker thread
        asyncio.get_running_loop()


def test_slicer_prepares_and_collects_in_a_thread(tmp_path, monkeypatch):
    """Writing the edited project (build_command) and reading the result (_collect) don't run in the event loop."""
    calls = []

    def build_command(job):
        _off_loop()
        calls.append("build")
        return ["orca", "--slice", "0", str(job.workdir / "input.3mf")]

    def collect(job, code, logtext, secs):
        _off_loop()
        calls.append("collect")
        return {"output": "print.gcode", "code": code}

    async def runner(job, cmd):
        calls.append("run")
        return 0, "log", cmd, 1.0

    monkeypatch.setattr(slicer, "build_command", build_command)
    monkeypatch.setattr(slicer, "_collect", collect)
    w = tmp_path / "5"
    job = slicer.SliceJob(source=tmp_path / "a.3mf", source_name="a.3mf", model_id="snapmaker_u1", workdir=w, plate=1)
    res = asyncio.run(slicer.run(job, runner=runner))
    assert res == {"output": "print.gcode", "code": 0} and calls == ["build", "run", "collect"]
    assert (w / "slice.log").read_text() == "log" and "--slice" in (w / "command.txt").read_text()


def test_device_result_unpacked_in_a_thread(tmp_path, monkeypatch):
    from app.engine import device

    real = device._extract
    seen = []

    def extract(*a, **kw):
        _off_loop()
        seen.append(True)
        return real(*a, **kw)

    monkeypatch.setattr(device, "_extract", extract)
    w = tmp_path / "9"
    w.mkdir()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("device-result.json", '{"code": 0}')

    async def main():
        fut = asyncio.get_running_loop().create_future()
        device._waits[w.name] = fut
        try:
            await device.accept_async(w, buf.getvalue())
            return await fut
        finally:
            device._waits.pop(w.name, None)

    assert asyncio.run(main()) == {"code": 0} and seen
