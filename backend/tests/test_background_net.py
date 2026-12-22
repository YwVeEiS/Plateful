"""Throttled logging and stopping tasks (app/background.py), the shared HTTP client (app/net.py) and the HTTP clients
of adapters and cameras: one per adapter/camera, closed by stop() (code audit E6/E7)."""

import asyncio
import logging

import httpx
import pytest

from app import background, cameras, net
from app.background import LogThrottle, stop_task
from app.printers import anycubic, moonraker, prusalink

# --- LogThrottle ----------------------------------------------------------------------------------------------------


def _fail(throttle: LogThrottle, key: str = "k") -> None:
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        throttle.exception(key, "Loop %s", key)


def test_throttle_logs_first_then_once_per_interval(monkeypatch, caplog):
    now = [1000.0]
    monkeypatch.setattr(background.time, "monotonic", lambda: now[0])
    log = logging.getLogger("test.throttle")
    t = LogThrottle(log, every=60)
    with caplog.at_level(logging.ERROR, logger="test.throttle"):
        _fail(t)
        for _ in range(5):
            now[0] += 5
            _fail(t)
        assert len(caplog.records) == 1
        first = caplog.records[0]
        assert first.exc_info and first.exc_info[0] is RuntimeError  # with traceback
        assert first.getMessage() == "Loop k"
        now[0] += 60
        _fail(t)
    assert len(caplog.records) == 2
    assert caplog.records[1].getMessage() == "Loop k (5 more since the last message)"


def test_throttle_keys_are_separate_and_ok_resets(monkeypatch, caplog):
    now = [1000.0]
    monkeypatch.setattr(background.time, "monotonic", lambda: now[0])
    t = LogThrottle(logging.getLogger("test.throttle"), every=60)
    with caplog.at_level(logging.ERROR, logger="test.throttle"):
        _fail(t, "a")
        _fail(t, "b")  # another key: logged right away
        _fail(t, "a")  # repeat: quiet
        assert [r.getMessage() for r in caplog.records] == ["Loop a", "Loop b"]
        t.ok("a")
        _fail(t, "a")  # after a success the next error shows at once, without a count
    assert [r.getMessage() for r in caplog.records] == ["Loop a", "Loop b", "Loop a"]


def test_stop_task_waits_and_logs_the_task_error(caplog):
    async def run():
        async def sleeper():
            await asyncio.sleep(10)

        t = asyncio.create_task(sleeper())
        await asyncio.sleep(0)
        await stop_task(t)
        assert t.cancelled()

        async def broken():
            raise ValueError("bug")

        b = asyncio.create_task(broken(), name="broken-task")
        await asyncio.sleep(0)
        with caplog.at_level(logging.ERROR, logger="app.background"):
            await stop_task(b)  # doesn't raise
        await stop_task(None)

    asyncio.run(run())
    assert any("broken-task" in r.getMessage() and r.exc_info for r in caplog.records)


# --- shared client --------------------------------------------------------------------------------------------------


def test_shared_client_reused_closed_and_per_loop():
    async def first():
        c = net.client()
        assert net.client() is c
        await net.close()
        assert c.is_closed
        c2 = net.client()  # used again after close: a fresh one
        assert c2 is not c and not c2.is_closed
        return c2

    old = asyncio.run(first())

    async def second():
        c = net.client()  # another event loop (asyncio.run): not the client of the old loop
        assert c is not old
        await net.close()

    asyncio.run(second())


def test_shared_client_keeps_no_cookies():
    seen = []

    def handler(request):
        seen.append(request.headers.get("cookie"))
        return httpx.Response(200, headers={"set-cookie": "session=abc; Path=/"})

    async def run():
        c = net.client()
        c._transport = httpx.MockTransport(handler)  # noqa: SLF001
        await c.get("http://example.test/a")
        await c.get("http://example.test/b")
        assert len(c.cookies) == 0
        await net.close()

    asyncio.run(run())
    assert seen == [None, None]


# --- clients of adapters and cameras ----------------------------------------------------------------------------------


async def _idle(self):
    await asyncio.sleep(3600)


@pytest.mark.parametrize(
    "cls,loop_name,attr,row",
    [
        (moonraker.MoonrakerAdapter, "_loop", "client", {"id": 1, "host": "printer.test", "model": "voron"}),
        (prusalink.PrusaLinkAdapter, "_loop", "client", {"id": 2, "host": "printer.test", "model": "mk4"}),
        (anycubic.AnycubicAdapter, "_run", "http", {"id": 3, "host": "printer.test", "model": "kobra"}),
    ],
)
def test_adapter_client_closed_after_stop(monkeypatch, cls, loop_name, attr, row):
    monkeypatch.setattr(cls, loop_name, _idle)  # no connection attempts

    async def run():
        async def on_change(*_):
            pass

        a = cls(row, on_change)
        await a.start()
        c = getattr(a, attr)
        assert isinstance(c, httpx.AsyncClient) and not c.is_closed
        await a.stop()
        assert c.is_closed and getattr(a, attr) is None

    asyncio.run(run())


def test_camera_client_reused_and_closed_after_stop(monkeypatch):
    jpg = b"\xff\xd8" + b"x" * 20 + b"\xff\xd9"
    made = []
    real = httpx.AsyncClient

    def factory(**kw):
        c = real(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=jpg)), **kw)
        made.append(c)
        return c

    monkeypatch.setattr(cameras.httpx, "AsyncClient", factory)

    async def run():
        f = cameras.Feed("1/cam", {"kind": "snapshot", "url": "http://cam.test/snap.jpg"})
        assert await f.snapshot(max_age=0) == jpg
        assert await f.snapshot(max_age=0) == jpg
        assert len(made) == 1  # one client for both pictures
        await f.stop()
        assert made[0].is_closed and f._http is None  # noqa: SLF001

    asyncio.run(run())


def test_camera_bug_is_logged_with_traceback(monkeypatch, caplog):
    real = httpx.AsyncClient

    def handler(request):
        raise RuntimeError("bug in the camera code")

    monkeypatch.setattr(cameras.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))

    async def run():
        f = cameras.Feed("9/cam", {"kind": "mjpeg", "url": "http://cam.test/stream"})
        with caplog.at_level(logging.INFO, logger="plateful.cameras"):
            await f._run()  # noqa: SLF001
        assert f.error == "camera_unavailable"  # same answer to viewers as before
        await f.stop()

    asyncio.run(run())
    assert any(r.levelno == logging.ERROR and r.exc_info for r in caplog.records)
