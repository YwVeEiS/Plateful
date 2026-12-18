"""Camera relay: at most one connection to the printer per camera, the frames go to all viewers.

Quellen:
    snapshot  still image URL, polled while someone is watching (U1, any snapshot URL)
    bambu     JPEG stream of the P1/A1 camera on port 6000 (TLS, 80-byte sign-in)
    mjpeg     MJPEG stream (e.g. an additional webcam)
    rtsps     video stream (X1 camera on port 322), ffmpeg turns it into JPEG frames
    flv       HTTP-FLV video stream (Anycubic, port 18088), also through ffmpeg; the source's optional
              "wake"/"sleep" coroutines start and stop the printer's camera around it

Without viewers the connection goes to sleep after IDLE_STOP seconds (the Bambu camera barely copes with
several connections, the U1 camera shouldn't run all the time).
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import ssl
import struct
import time
from collections.abc import AsyncIterator

import httpx

log = logging.getLogger("plateful.cameras")

IDLE_STOP = 20.0
SNAPSHOT_EVERY = 1.0
FRAME_TIMEOUT = 10.0
MAX_FRAME = 8_000_000
RTSP_FPS = 2  # frames per second from the video stream (saves CPU)


class CameraError(Exception):
    pass


class Feed:
    def __init__(self, key: str, source: dict) -> None:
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
        self._ensure()
        if self.frame and time.monotonic() - self.ts <= max_age:
            return self.frame
        self.error = None
        return await self._wait_new(self.seq, FRAME_TIMEOUT)

    async def stream(self) -> AsyncIterator[bytes]:
        self.viewers += 1
        try:
            self._ensure()
            seq = self.seq
            if self.frame and time.monotonic() - self.ts < 5:
                yield self.frame
            while True:
                self.last_use = time.monotonic()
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
                yield frame
        finally:
            self.viewers -= 1
            self.last_use = time.monotonic()

    def idle(self) -> bool:
        return self.viewers <= 0 and time.monotonic() - self.last_use > IDLE_STOP

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass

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
        except Exception as e:  # noqa: BLE001
            log.info("Camera %s: %s", self.key, e)
            await self._fail("camera_unavailable")

    async def _run_snapshot(self) -> None:
        async with httpx.AsyncClient(timeout=httpx.Timeout(8, connect=4)) as c:
            while not self.idle():
                t0 = time.monotonic()
                r = await c.get(self.source["url"])
                if r.status_code == 200 and r.content[:2] == b"\xff\xd8":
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
                if img[:2] == b"\xff\xd8":
                    await self._publish(img)
        finally:
            writer.close()

    async def _run_mjpeg(self) -> None:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15, connect=5)) as c:
            async with c.stream("GET", self.source["url"]) as r:
                if r.status_code != 200:
                    await self._fail("camera_unavailable")
                    return
                buf = b""
                async for chunk in r.aiter_bytes():
                    buf += chunk
                    while True:
                        start = buf.find(b"\xff\xd8")
                        end = buf.find(b"\xff\xd9", start + 2) if start >= 0 else -1
                        if start < 0 or end < 0:
                            break
                        await self._publish(buf[start : end + 2])
                        buf = buf[end + 2 :]
                    if len(buf) > MAX_FRAME:
                        buf = b""
                    if self.idle():
                        return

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
            *input_args,
            "-i",
            self.source["url"],
            "-an",
            "-vf",
            f"fps={RTSP_FPS}",
            "-q:v",
            "6",
            "-f",
            "mjpeg",
            "pipe:1",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            buf = b""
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
                buf += chunk
                while True:
                    start = buf.find(b"\xff\xd8")
                    end = buf.find(b"\xff\xd9", start + 2) if start >= 0 else -1
                    if start < 0 or end < 0:
                        break
                    await self._publish(buf[start : end + 2])
                    buf = buf[end + 2 :]
                if len(buf) > MAX_FRAME:
                    buf = b""
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()


class Relay:
    def __init__(self) -> None:
        self.feeds: dict[str, Feed] = {}
        self._reaper: asyncio.Task | None = None

    def feed(self, key: str, source: dict) -> Feed:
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


def mjpeg_response_iter(feed: Feed) -> AsyncIterator[bytes]:
    async def gen():
        async for frame in feed.stream():
            yield (
                b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                + str(len(frame)).encode()
                + b"\r\n\r\n"
                + frame
                + b"\r\n"
            )

    return gen()
