"""Camera relay: frames cut out of a byte stream, the U1's MJPEG stream instead of polling, single pictures without a
stream, the rate cap per viewer and the boundary right after each frame. Fake cameras through httpx.MockTransport."""

import asyncio
import time

import httpx
import pytest

from app import cameras
from app.cameras import Feed, JpegSplitter, mjpeg_response_iter
from app.printers.moonraker import mjpeg_stream_url


def jpg(n: int, size: int = 50) -> bytes:
    return b"\xff\xd8" + bytes([n % 200]) * size + b"\xff\xd9"


def multipart(frames: list[bytes]) -> bytes:
    return b"".join(
        b"--b\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n%s\r\n" % (len(f), f) for f in frames
    )


@pytest.fixture
def fake_http(monkeypatch):
    """httpx.AsyncClient of the relay with a handler: fake_http(handler) → list of requested URLs."""
    real = httpx.AsyncClient
    seen: list[str] = []

    def install(handler):
        def wrapped(request):
            seen.append(str(request.url))
            return handler(request)

        monkeypatch.setattr(cameras.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(wrapped)))
        return seen

    return install


# --- JpegSplitter ------------------------------------------------------------------------------------------------


def test_splitter_cuts_frames_in_any_chunks():
    frames = [jpg(i, 30 + i) for i in range(5)]
    data = multipart(frames)
    for size in (1, 2, 3, 7, 64, len(data)):
        split, out = JpegSplitter(), []
        for i in range(0, len(data), size):
            out += split.feed(data[i : i + size])
        assert out == frames, size


def test_splitter_skips_garbage_and_drops_a_runaway_frame():
    split = JpegSplitter(limit=100)
    assert split.feed(b"junk\xff") == []
    assert split.feed(b"\xd8" + b"x" * 200) == []  # no end in sight: buffer dropped
    assert split.buf == bytearray()
    assert split.feed(jpg(1)) == [jpg(1)]


# --- Moonraker: where the MJPEG stream is ---------------------------------------------------------------------------


def test_stream_url_of_moonraker_webcams():
    snap = "http://printer.invalid/webcam/snapshot.jpg"
    # camera-streamer (U1): announces WebRTC, serves MJPEG next to the still image
    cs = {"service": "webrtc-camerastreamer", "stream_url": "/webcam/webrtc"}
    assert mjpeg_stream_url(cs, snap) == "http://printer.invalid/webcam/stream.mjpg"
    assert mjpeg_stream_url(cs, "http://p.invalid/webcam/snapshot") == "http://p.invalid/webcam/stream"
    # crowsnest / mjpg-streamer: stream_url is the MJPEG stream
    ms = {"service": "mjpegstreamer", "stream_url": "/webcam/?action=stream"}
    assert mjpeg_stream_url(ms, "http://p.invalid/webcam/?action=snapshot") == "http://p.invalid/webcam/?action=stream"
    full = {"service": "mjpegstreamer-adaptive", "stream_url": "http://cam.invalid:8080/stream"}
    assert mjpeg_stream_url(full, snap) == "http://cam.invalid:8080/stream"
    # WebRTC/HLS only: no MJPEG, keep polling
    assert mjpeg_stream_url({"service": "webrtc-go2rtc", "stream_url": "/x"}, snap) is None
    assert mjpeg_stream_url({"service": "hlsstream", "stream_url": "/x.m3u8"}, snap) is None


# --- Feed --------------------------------------------------------------------------------------------------------


SNAP = "http://cam.invalid/snapshot.jpg"
STREAM = "http://cam.invalid/stream.mjpg"


def test_live_viewer_reads_the_mjpeg_stream_instead_of_polling(fake_http):
    frames = [jpg(i) for i in range(6)]

    def handler(req):
        if str(req.url) == STREAM:
            return httpx.Response(
                200, headers={"content-type": "multipart/x-mixed-replace; boundary=b"}, content=multipart(frames)
            )
        return httpx.Response(200, content=jpg(99))

    seen = fake_http(handler)

    async def run():
        feed = Feed("1/main", {"kind": "snapshot", "url": SNAP, "stream_url": STREAM})
        got = []
        async for f in feed.stream(fps=15):
            got.append(f)
            if f == frames[-1]:
                break
        await feed.stop()
        return feed, got

    feed, got = asyncio.run(run())
    assert got[-1] == frames[-1]
    assert SNAP not in seen and not feed.no_stream


def test_without_mjpeg_stream_it_polls_the_still_image(fake_http, monkeypatch):
    monkeypatch.setattr(cameras, "SNAPSHOT_EVERY", 0.05)
    n = 0

    def handler(req):
        nonlocal n
        if str(req.url) == STREAM:
            return httpx.Response(404)
        n += 1
        return httpx.Response(200, content=jpg(n))

    fake_http(handler)

    async def run():
        feed = Feed("1/main", {"kind": "snapshot", "url": SNAP, "stream_url": STREAM})
        got = []
        async for f in feed.stream(fps=15):
            got.append(f)
            if len(got) == 3:
                break
        await feed.stop()
        return feed, got

    feed, got = asyncio.run(run())
    assert feed.no_stream
    assert len(set(got)) == 3


def test_single_pictures_dont_open_the_stream(fake_http):
    def handler(req):
        assert str(req.url) == SNAP
        return httpx.Response(200, content=jpg(1))

    seen = fake_http(handler)

    async def run():
        feed = Feed("1/main", {"kind": "snapshot", "url": SNAP, "stream_url": STREAM})
        pics = await asyncio.gather(*(feed.snapshot() for _ in range(5)))  # printer card + detection at once
        assert feed._task is None  # no stream, no polling loop
        assert await feed.snapshot() == jpg(1)  # still fresh: no new request
        return pics

    assert asyncio.run(run()) == [jpg(1)] * 5
    assert seen == [SNAP]


def test_single_picture_error(fake_http):
    fake_http(lambda req: httpx.Response(500))

    async def run():
        with pytest.raises(cameras.CameraError):
            await Feed("1/main", {"kind": "snapshot", "url": SNAP}).snapshot()

    asyncio.run(run())


def test_viewer_gets_the_newest_frame_at_its_rate():
    async def run():
        feed = Feed("1/main", {"kind": "test"})

        async def source():  # 100 fps camera
            i = 0
            while True:
                i += 1
                await feed._publish(jpg(i))
                await asyncio.sleep(0.01)

        feed._run = source
        got, t0 = [], time.monotonic()
        async for f in feed.stream(fps=5):
            got.append((time.monotonic() - t0, f, feed.frame))
            if len(got) == 5:
                break
        await feed.stop()
        return got

    got = asyncio.run(run())
    gaps = [b[0] - a[0] for a, b in zip(got, got[1:])]
    assert all(g >= 0.19 for g in gaps), gaps  # 5 fps
    assert all(f == newest for _, f, newest in got[1:])  # frames in between skipped, no backlog


def test_boundary_comes_right_after_each_frame():
    async def run():
        feed = Feed("1/main", {"kind": "test"})
        frames = [jpg(1), jpg(2)]

        async def stream(fps):
            for f in frames:
                yield f

        feed.stream = stream
        return b"".join([part async for part in mjpeg_response_iter(feed, 8)])

    body = asyncio.run(run())
    assert body.startswith(b"--frame\r\n")
    assert body.endswith(jpg(2) + b"\r\n--frame\r\n")
    assert body.count(b"--frame\r\n") == 3


def test_ffmpeg_makes_more_frames_and_scales(monkeypatch):
    args = []

    async def fake_exec(*a, **kw):
        args.extend(a)
        raise OSError("stop")

    monkeypatch.setattr(cameras.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(cameras.asyncio, "create_subprocess_exec", fake_exec)

    async def run():
        feed = Feed("2/main", {"kind": "rtsps", "url": "rtsps://cam.invalid/live", "code": "x"})
        with pytest.raises(OSError):
            await feed._run_rtsps()

    asyncio.run(run())
    vf = args[args.index("-vf") + 1]
    assert f"fps={cameras.VIDEO_FPS}" in vf and "scale=" in vf
    assert cameras.VIDEO_FPS >= 5
    assert args.index("nobuffer") < args.index("-i")


@pytest.mark.parametrize(
    ("query", "ctype"),
    [("", "multipart/x-mixed-replace; boundary=frame"), ("&raw=1", "application/octet-stream")],
)
def test_stream_endpoint_raw_is_the_same_body_without_the_multipart_type(client, admin, monkeypatch, query, ctype):
    """WebKit's fetch rejects multipart/x-mixed-replace ("Load failed"): the web app asks for raw=1 and reads the
    same framing as application/octet-stream; <img> on the stream keeps the multipart type."""
    from app.printers import api

    feed = Feed("1/main", {"kind": "test"})

    async def stream(fps):
        for n in (1, 2):
            yield jpg(n)

    feed.stream = stream
    monkeypatch.setattr(api, "_feed", lambda printer_id, cam: feed)
    r = client.get(f"/api/printers/1/cameras/main/stream.mjpeg?fps=8{query}")
    assert r.status_code == 200
    assert r.headers["content-type"] == ctype
    assert r.headers["x-accel-buffering"] == "no"
    assert r.content == (
        b"--frame\r\n"
        + b"".join(
            b"Content-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n%s\r\n--frame\r\n" % (len(jpg(n)), jpg(n))
            for n in (1, 2)
        )
    )
