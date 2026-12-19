"""Camera relay: at most one connection to the printer per camera, the frames go to all viewers.

Quellen:
    snapshot  still image URL (U1, any snapshot URL). A single picture (printer card, failure detection) is fetched
              once; a live viewer gets the printer's MJPEG stream ("stream_url", e.g. 15 fps on the U1) and only
              without one the still image polled every SNAPSHOT_EVERY seconds
    bambu     JPEG stream of the P1/A1 camera on port 6000 (TLS, 80-byte sign-in)
    mjpeg     MJPEG stream (e.g. an additional webcam)
    rtsps     video stream (X1 camera on port 322), ffmpeg turns it into JPEG frames
    flv       HTTP-FLV video stream (Anycubic, port 18088), also through ffmpeg; the source's optional
              "wake"/"sleep" coroutines start and stop the printer's camera around it

Without viewers the connection goes to sleep after IDLE_STOP seconds (the Bambu camera barely copes with
several connections, the U1 camera shouldn't run all the time). Each viewer gets only the newest frame, at most
`fps` per second (no backlog for a slow phone); the upstream connection reads every frame.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import ssl
import struct
import time
from collections.abc import AsyncIterator, Mapping
from typing import Any

import httpx

from .background import LogThrottle, stop_task

log = logging.getLogger("plateful.cameras")

IDLE_STOP = 20.0
SNAPSHOT_EVERY = 1.0
FRAME_TIMEOUT = 10.0
SNAP_TIMEOUT = httpx.Timeout(8, connect=4)  # one still image
STREAM_TIMEOUT = httpx.Timeout(15, connect=5)  # MJPEG stream: longest gap between two chunks
MAX_FRAME = 8_000_000
VIDEO_FPS = 8  # frames per second ffmpeg makes from a video stream (decoding costs the same, encoding is cheap)
VIDEO_WIDTH = 1280  # wider video is scaled down (smaller frames for phones, less JPEG work)
STREAM_FPS = 8  # default rate of a live viewer
MAX_FPS = 15
SOI, EOI = b"\xff\xd8", b"\xff\xd9"


class JpegSplitter:
    """Cuts JPEG frames out of a byte stream (MJPEG multipart, ffmpeg's mjpeg output). Works in place on one buffer
    and never scans the same bytes twice, so a 15 fps stream of 200 KB frames costs next to nothing."""

    def __init__(self, limit: int = MAX_FRAME) -> None:
        self.buf = bytearray()
        self.limit = limit
        self._scan = 0  # bytes before this offset hold no end marker of the current frame

    def feed(self, chunk: bytes) -> list[bytes]:
        self.buf += chunk
        out: list[bytes] = []
        while True:
            start = self.buf.find(SOI)
            if start < 0:
                del self.buf[: max(0, len(self.buf) - 1)]  # keep a possible half marker
                self._scan = 0
                break
            if start:
                del self.buf[:start]
                self._scan = max(0, self._scan - start)
            end = self.buf.find(EOI, max(2, self._scan))
            if end < 0:
                self._scan = max(2, len(self.buf) - 1)
                break
            out.append(bytes(self.buf[: end + 2]))
            del self.buf[: end + 2]
            self._scan = 0
        if len(self.buf) > self.limit:
            self.buf.clear()
            self._scan = 0
        return out


class CameraError(Exception):
    pass


# Camera off, unreachable or sending garbage: expected, logged in one line (anything else also with a traceback)
_UNREACHABLE = (CameraError, httpx.HTTPError, OSError, TimeoutError, asyncio.IncompleteReadError)
_errors = LogThrottle(log)


class Feed:
    def __init__(self, key: str, source: Mapping[str, Any]) -> None:
        self.key = key
        self.source = source
        self.frame: bytes | None = None
        self.ts = 0.0
        self.seq = 0
        self.error: str | None = None
        self.viewers = 0
        self.last_use = time.monotonic()
        self._cond = asyncio.Condition()
        self._task: asyncio.Task | None = None
        self._once = asyncio.Lock()
        self.no_stream = False  # the printer's MJPEG stream didn't work: poll the still image instead
        self._http: httpx.AsyncClient | None = None  # one connection pool per camera, closed in stop()

    def _client(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(timeout=SNAP_TIMEOUT)
        return self._http

    # --- Abnehmer --------------------------------------------------------------------
    def _ensure(self) -> None:
        self.last_use = time.monotonic()
        if not self._task or self._task.done():
            self._task = asyncio.create_task(self._run(), name=f"camera-{self.key}")

    async def _wait_new(self, after_seq: int, timeout: float) -> bytes:
        async with self._cond:
            try:
                await asyncio.wait_for(self._cond.wait_for(lambda: self.seq > after_seq or self.error), timeout)
            except TimeoutError:
                raise CameraError("camera_timeout") from None
        if self.seq > after_seq and self.frame:
            return self.frame
        raise CameraError(self.error or "camera_unavailable")

    async def snapshot(self, max_age: float = 3.0) -> bytes:
        if self.frame and time.monotonic() - self.ts <= max_age:
            self.last_use = time.monotonic()
            return self.frame
        if self.source.get("kind") == "snapshot" and not (self._task and not self._task.done()):
            return await self._fetch_once(max_age)
        self._ensure()
        self.error = None
        return await self._wait_new(self.seq, FRAME_TIMEOUT)

    async def _fetch_once(self, max_age: float) -> bytes:
        """One still image without opening the stream (printer card, failure detection); parallel requests share it."""
        async with self._once:
            if self.frame and time.monotonic() - self.ts <= max_age:
                return self.frame
            try:
                r = await self._client().get(self.source["url"], timeout=SNAP_TIMEOUT)
            except httpx.HTTPError:
                raise CameraError("camera_unavailable") from None
            if r.status_code != 200 or r.content[:2] != SOI:
                raise CameraError("camera_unavailable")
            await self._publish(r.content)
            return r.content

    async def stream(self, fps: float = STREAM_FPS) -> AsyncIterator[bytes]:
        gap = 1 / max(0.2, min(float(fps), MAX_FPS))
        self.viewers += 1
        try:
            self._ensure()
            seq = self.seq
            sent = 0.0
            if self.frame and time.monotonic() - self.ts < 5:
                sent = time.monotonic()
                yield self.frame
            while True:
                self.last_use = time.monotonic()
                wait = sent + gap - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)  # frames in between are skipped, the next one is the newest
                if self._task and self._task.done():
                    # source dropped (camera gone): wait briefly, reconnect
                    await asyncio.sleep(3)
                    self.error = None
                    self._ensure()
                try:
                    frame = await self._wait_new(seq, 30)
                except CameraError:
                    await asyncio.sleep(0.5)
                    continue
                seq = self.seq
                sent = time.monotonic()
                yield frame
        finally:
            self.viewers -= 1
            self.last_use = time.monotonic()

    def idle(self) -> bool:
        return self.viewers <= 0 and time.monotonic() - self.last_use > IDLE_STOP

    async def stop(self) -> None:
        await stop_task(self._task)
        c, self._http = self._http, None
        if c is not None:
            await c.aclose()

    # --- Quelle ----------------------------------------------------------------------
    async def _publish(self, data: bytes) -> None:
        async with self._cond:
            self.frame = data
            self.ts = time.monotonic()
            self.seq += 1
            self.error = None
            self._cond.notify_all()

    async def _fail(self, code: str) -> None:
        async with self._cond:
            self.error = code
            self._cond.notify_all()

    async def _run(self) -> None:
        kind = self.source.get("kind")
        try:
            if kind == "snapshot":
                if self.source.get("stream_url") and not self.no_stream and await self._run_mjpeg(snapshot_kind=True):
                    return
                await self._run_snapshot()
            elif kind == "bambu":
                await self._run_bambu()
            elif kind == "mjpeg":
                await self._run_mjpeg()
            elif kind == "rtsps":
                await self._run_rtsps()
            elif kind == "flv":
                await self._run_flv()
            else:
                await self._fail("camera_unavailable")
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 – task boundary: viewers get "camera_unavailable" and retry
            if not isinstance(e, _UNREACHABLE):
                _errors.exception(self.key, "Camera %s", self.key)
            log.info("Camera %s: %s", self.key, e)
            await self._fail("camera_unavailable")

    async def _run_snapshot(self) -> None:
        c = self._client()
        while not self.idle():
            t0 = time.monotonic()
            r = await c.get(self.source["url"], timeout=SNAP_TIMEOUT)
            if r.status_code == 200 and r.content[:2] == SOI:
                await self._publish(r.content)
            else:
                await self._fail("camera_unavailable")
                return
            await asyncio.sleep(max(0.05, SNAPSHOT_EVERY - (time.monotonic() - t0)))

    async def _run_bambu(self) -> None:
        host, code = self.source["host"], self.source.get("code") or ""
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # the printer's self-signed certificate
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, 6000, ssl=ctx), 10)
        try:
            auth = struct.pack("<IIII", 0x40, 0x3000, 0, 0) + b"bblp".ljust(32, b"\0") + code.encode().ljust(32, b"\0")
            writer.write(auth)
            await writer.drain()
            while not self.idle():
                head = await asyncio.wait_for(reader.readexactly(16), 15)
                size = struct.unpack("<I", head[:4])[0]
                if not 0 < size < MAX_FRAME:
                    raise CameraError("bad frame")
                img = await asyncio.wait_for(reader.readexactly(size), 15)
                if img[:2] == SOI:
                    await self._publish(img)
        finally:
            writer.close()

    async def _run_mjpeg(self, snapshot_kind: bool = False) -> bool:
        """Reads an MJPEG stream. For a still-image source ("stream_url" next to "url") False means: the address
        doesn't deliver a stream, poll the still image instead (remembered in no_stream)."""
        url = self.source["stream_url"] if snapshot_kind else self.source["url"]
        seq0 = self.seq
        try:
            async with self._client().stream("GET", url, timeout=STREAM_TIMEOUT) as r:
                multipart = r.headers.get("content-type", "").lower().startswith("multipart/")
                if r.status_code != 200 or (snapshot_kind and not multipart):
                    if snapshot_kind:
                        log.info("Camera %s: no MJPEG stream (%s), polling the still image", self.key, r.status_code)
                        self.no_stream = True
                        return False
                    await self._fail("camera_unavailable")
                    return True
                split = JpegSplitter()
                async for chunk in r.aiter_bytes():
                    for frame in split.feed(chunk):
                        await self._publish(frame)
                    if self.idle():
                        break
                return True
        except httpx.HTTPError:
            if snapshot_kind and self.seq == seq0:  # not a single frame: no stream at this address
                self.no_stream = True
                return False
            raise

    async def _run_flv(self) -> None:
        wake, sleep = self.source.get("wake"), self.source.get("sleep")
        if not shutil.which("ffmpeg"):
            await self._fail("camera_needs_ffmpeg")
            return
        if wake:
            await wake()
        try:
            await self._run_ffmpeg([])
        finally:
            if sleep:
                await sleep()

    async def _run_rtsps(self) -> None:
        await self._run_ffmpeg(["-rtsp_transport", "tcp"])

    async def _run_ffmpeg(self, input_args: list[str]) -> None:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            await self._fail("camera_needs_ffmpeg")
            return
        proc = await asyncio.create_subprocess_exec(
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-fflags",
            "nobuffer",
            "-flags",
            "low_delay",
            *input_args,
            "-i",
            self.source["url"],
            "-an",
            "-vf",
            f"fps={VIDEO_FPS},scale='min({VIDEO_WIDTH},iw)':-2",
            "-q:v",
            "6",
            "-f",
            "mjpeg",
            "pipe:1",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            split = JpegSplitter()
            while not self.idle():
                chunk = await asyncio.wait_for(proc.stdout.read(65536), 20)
                if not chunk:
                    err = (await proc.stderr.read()).decode(errors="ignore").strip().splitlines()
                    # credentials are in the URL: keep it out of the log
                    log.info(
                        "Camera %s: ffmpeg ended (%s)",
                        self.key,
                        (err[-1] if err else "").replace(self.source.get("code") or "\0", "***")[:200],
                    )
                    await self._fail("camera_unavailable")
                    return
                for frame in split.feed(chunk):
                    await self._publish(frame)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()


class Relay:
    def __init__(self) -> None:
        self.feeds: dict[str, Feed] = {}
        self._reaper: asyncio.Task | None = None

    def feed(self, key: str, source: Mapping[str, Any]) -> Feed:
        f = self.feeds.get(key)
        if f is None or f.source != source:
            if f is not None:
                asyncio.ensure_future(f.stop())
            f = self.feeds[key] = Feed(key, source)
        if not self._reaper or self._reaper.done():
            self._reaper = asyncio.create_task(self._reap())
        return f

    def drop(self, prefix: str) -> None:
        for k in [k for k in self.feeds if k.startswith(prefix)]:
            asyncio.ensure_future(self.feeds.pop(k).stop())

    async def _reap(self) -> None:
        while self.feeds:
            await asyncio.sleep(10)
            for k, f in list(self.feeds.items()):
                if f.idle() and time.monotonic() - f.last_use > IDLE_STOP * 6:
                    self.feeds.pop(k, None)
                    await f.stop()

    async def stop(self) -> None:
        for f in list(self.feeds.values()):
            await f.stop()
        self.feeds.clear()


relay = Relay()


def mjpeg_response_iter(feed: Feed, fps: float = STREAM_FPS) -> AsyncIterator[bytes]:
    """multipart/x-mixed-replace with the boundary right after each frame: browsers show a part only once its
    closing boundary arrives, with the boundary in front of the next frame every picture would come one frame late."""

    async def gen():
        yield b"--frame\r\n"
        async for frame in feed.stream(fps):
            yield (
                b"Content-Type: image/jpeg\r\nContent-Length: "
                + str(len(frame)).encode()
                + b"\r\n\r\n"
                + frame
                + b"\r\n--frame\r\n"
            )

    return gen()
