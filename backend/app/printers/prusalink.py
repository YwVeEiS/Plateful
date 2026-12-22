"""Prusa printers over PrusaLink (local HTTP API v1, MK4/MK4S, CORE One, XL, MINI, MK3.5, MK3S with PrusaLink).

Sign-in: HTTP Digest with user "maker" and the password from the printer (Settings → Network → PrusaLink).
Older PrusaLink versions use an API key instead; Plateful sends the stored code as both, so either works.

State: polled every 2 s while printing, 5 s otherwise (GET /api/v1/status, /api/v1/job while a job runs).
Printing: PUT /api/v1/files/<storage>/plateful/<name> with Print-After-Upload. PrusaLink has no tool mapping;
the XL takes the tools as sliced. Pause/resume/stop go to /api/v1/job/<id>.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import quote

import httpx

from ..background import LogThrottle, stop_task
from .base import Adapter, OnChange, PrinterError, empty_state
from .types import JSON, JobOptions, PrinterState, Status

log = logging.getLogger("plateful.prusalink")
_errors = LogThrottle(log)
# printer off, network gone, wrong password: expected, logged in one line
_UNREACHABLE = (httpx.HTTPError, OSError, TimeoutError, ValueError, PrinterError)

USER = "maker"
UPLOAD_DIR = "plateful"
STATUS: dict[str, Status] = {
    "IDLE": "idle",
    "READY": "idle",
    "BUSY": "preparing",
    "PRINTING": "printing",
    "PAUSED": "paused",
    "FINISHED": "finished",
    "STOPPED": "idle",
    "ERROR": "error",
    "ATTENTION": "paused",
}


def _client(host: str, port: int | None, code: str | None, timeout: float = 8) -> httpx.AsyncClient:
    base = f"http://{host}" + (f":{port}" if port and port != 80 else "")
    headers = {"Accept": "application/json"}
    auth = None
    if code:
        headers["X-Api-Key"] = code
        auth = httpx.DigestAuth(USER, code)
    return httpx.AsyncClient(base_url=base, timeout=httpx.Timeout(timeout, connect=4), headers=headers, auth=auth)


def _f(v: object) -> float | None:
    try:
        return float(v)  # type: ignore[arg-type]  # anything the printer sends; not a number → None
    except (TypeError, ValueError):
        return None


class PrusaLinkAdapter(Adapter):
    protocol = "prusalink"

    def __init__(self, printer: JSON, on_change: OnChange) -> None:
        super().__init__(printer, on_change)
        self.client: httpx.AsyncClient | None = None
        self.task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._fails = 0
        self._info: JSON | None = None
        self._storage: str | None = None  # URL segment of the storage to upload to (e.g. "usb", "local")
        self._job_id: int | None = None

    async def start(self) -> None:
        self.client = _client(self.printer["host"], self.printer.get("port"), self.printer.get("access_code"))
        self.task = asyncio.create_task(self._loop(), name=f"prusalink-{self.id}")

    async def stop(self) -> None:
        await stop_task(self.task)
        c, self.client = self.client, None
        if c is not None:
            await c.aclose()

    def _api(self) -> httpx.AsyncClient:
        if self.client is None:
            raise PrinterError("printer_offline")
        return self.client

    async def _discover(self) -> None:
        """Once per connection: nozzle and the storage to upload to."""
        r = await self._api().get("/api/v1/info")
        _ok(r)
        self._info = r.json()
        self._storage = None
        try:
            s = await self._api().get("/api/v1/storage")
            if s.status_code == 200:
                usable = [
                    x
                    for x in s.json().get("storage_list", [])
                    if x.get("available") and not x.get("read_only") and x.get("path")
                ]
                # USB stick first (MK4, CORE One, XL, MINI), then the printer's own storage (PrusaLink on a Pi)
                usable.sort(key=lambda x: {"USB": 0, "LOCAL": 1, "SDCARD": 2}.get(x.get("type"), 3))
                if usable:
                    self._storage = usable[0]["path"].strip("/")
        except (httpx.HTTPError, ValueError):
            pass

    async def _loop(self) -> None:
        while True:
            try:
                if self._info is None:
                    await self._discover()
                r = await self._api().get("/api/v1/status")
                _ok(r)
                status = r.json()
                job = None
                if (status.get("job") or {}).get("id") is not None:
                    j = await self._api().get("/api/v1/job")
                    job = j.json() if j.status_code == 200 else None
                await self._changed(self._normalize(status, job))
                self._fails = 0
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 – printer off, network gone, wrong password; keep polling
                if not isinstance(e, _UNREACHABLE):
                    _errors.exception(f"{self.id}:poll", "PrusaLink %s: polling", self.printer.get("host"))
                self._fails += 1
                if self._fails >= 2 and self.state["status"] != "offline":
                    log.info("PrusaLink %s not reachable: %s", self.printer.get("host"), e)
                    await self._changed(empty_state())
                    self._info = None
            busy = self.state["status"] in ("printing", "paused", "preparing")
            try:
                await asyncio.wait_for(self._wake.wait(), 2 if busy else (5 if self._fails < 3 else 15))
            except TimeoutError:
                pass
            self._wake.clear()

    def _normalize(self, s: JSON, job: JSON | None) -> PrinterState:
        st = empty_state()
        p = s.get("printer") or {}
        raw = str(p.get("state") or "").upper()
        status = STATUS.get(raw, "idle")
        st["status"] = status
        if raw == "ATTENTION":
            st["stage"] = "attention"  # filament runout, crash detection …: needs someone at the printer
        if raw == "ERROR":
            st["error"] = (p.get("status_printer") or {}).get("message") or "print_failed"
        st["temps"] = {
            "nozzle": [{"cur": round(_f(p.get("temp_nozzle")) or 0), "target": round(_f(p.get("target_nozzle")) or 0)}],
            "bed": {"cur": round(_f(p.get("temp_bed")) or 0), "target": round(_f(p.get("target_bed")) or 0)},
        }
        nd = _f((self._info or {}).get("nozzle_diameter"))
        if nd:
            st["nozzle"] = {"diameter": f"{nd:g}", "type": None}
        j = s.get("job") or {}
        self._job_id = j.get("id") if j.get("id") is not None else (job or {}).get("id")
        if status in ("printing", "paused", "preparing", "finished") and (j or job):
            prog = _f(j.get("progress") if j.get("progress") is not None else (job or {}).get("progress"))
            if prog is not None:
                st["progress"] = round(min(1.0, prog / 100), 4)
            elif status == "finished":
                st["progress"] = 1.0
            rem = j.get("time_remaining", (job or {}).get("time_remaining"))
            st["remaining"] = rem if isinstance(rem, (int, float)) and rem >= 0 and status != "finished" else None
            el = j.get("time_printing", (job or {}).get("time_printing"))
            st["elapsed"] = el if isinstance(el, (int, float)) else None
        f = (job or {}).get("file") or {}
        if f:
            st["job_file"] = (
                (f.get("path") or "").rstrip("/") + "/" + (f.get("name") or "") if f.get("path") else f.get("name")
            )
            st["job_name"] = f.get("display_name") or f.get("name")
        return st

    async def send_job(self, path: Path, remote_name: str, mapping: list[int], start: bool, options: JobOptions) -> str:
        if not self.client:
            raise PrinterError("printer_offline")
        if not self._storage:
            await self._discover()
        if not self._storage:
            raise PrinterError("upload_failed", "no writable storage (USB stick inserted?)")
        url = f"/api/v1/files/{quote(self._storage)}/{UPLOAD_DIR}/{quote(remote_name)}"
        size = path.stat().st_size

        async def body() -> AsyncIterator[bytes]:
            with open(path, "rb") as fh:
                while chunk := fh.read(256 * 1024):
                    yield chunk

        try:
            r = await self.client.put(
                url,
                content=body(),
                timeout=httpx.Timeout(900, connect=5),
                headers={
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(size),
                    "Print-After-Upload": "?1" if start else "?0",
                    "Overwrite": "?1",
                },
            )
        except httpx.HTTPError as e:
            raise PrinterError("upload_failed", str(e)) from None
        if r.status_code == 409 and start:
            raise PrinterError("printer_busy", r.text[:200])
        if r.status_code >= 300:
            raise PrinterError("upload_failed", f"{r.status_code} {r.text[:200]}")
        self._wake.set()
        return f"{UPLOAD_DIR}/{remote_name}"

    async def command(self, action: str) -> None:
        if action not in ("pause", "resume", "cancel"):
            raise PrinterError("invalid_action")
        if not self.client or self._job_id is None:
            raise PrinterError("printer_refused", "no job")
        try:
            if action == "cancel":
                r = await self.client.delete(f"/api/v1/job/{self._job_id}")
            else:
                r = await self.client.put(f"/api/v1/job/{self._job_id}/{action}")
        except httpx.HTTPError as e:
            raise PrinterError("printer_unreachable", str(e)) from None
        if r.status_code >= 300:
            raise PrinterError("printer_refused", r.text[:300])
        self._wake.set()


def _ok(r: httpx.Response) -> None:
    if r.status_code == 401:
        raise PrinterError("access_denied")
    r.raise_for_status()


async def probe(host: str, code: str | None, port: int | None = None, timeout: float = 4) -> JSON | None:
    """Is there a PrusaLink at host? With code: check sign-in too (raises PrinterError access_denied).
    Returns name and printer type (MK4, COREONE, …) when signed in."""
    async with _client(host, port, code, timeout) as c:
        try:
            r = await c.get("/api/version")
        except httpx.HTTPError:
            return None
        if r.status_code == 401:
            if code:
                raise PrinterError("access_denied")
            # without the password: only say yes when the printer clearly is a Prusa (server header or its web UI)
            if "prusa" in (r.headers.get("server") or "").lower() or await _prusa_page(c):
                return {
                    "protocol": "prusalink",
                    "host": host,
                    "port": port,
                    "model": None,
                    "name": "Prusa",
                    "serial": None,
                }
            return None
        if r.status_code != 200:
            return None
        try:
            v = r.json()
        except ValueError:
            return None
        if "api" not in v and "printer" not in v:
            return None
        name = "Prusa"
        try:
            info = (await c.get("/api/v1/info")).json()
            name = info.get("name") or info.get("hostname") or name
        except (httpx.HTTPError, ValueError):
            pass
        return {
            "protocol": "prusalink",
            "host": host,
            "port": port,
            "model": model_for(v.get("printer")),
            "name": name,
            "serial": None,
            "printer_type": v.get("printer"),
        }


async def _prusa_page(c: httpx.AsyncClient) -> bool:
    try:
        r = await c.get("/", headers={"Accept": "text/html"})
    except httpx.HTTPError:
        return False
    return r.status_code == 200 and "prusalink" in r.text[:20000].lower()


# printer type from /api/version → Orca machine profile (0.4 nozzle)
TYPES = {
    "MK4": "Prusa MK4",
    "MK4S": "Prusa MK4S",
    "MK3.9": "Prusa MK4",
    "MK3.9S": "Prusa MK4S",
    "MK3.5": "Prusa MK3.5",
    "MK3.5S": "Prusa MK3.5",
    "MK3S": "Prusa MK3S",
    "MK3": "Prusa MK3S",
    "MINI": "Prusa MINI",
    "MINIIS": "Prusa MINIIS",
    "XL": "Prusa XL",
    "COREONE": "Prusa CORE One",
    "CORE ONE": "Prusa CORE One",
}


def model_for(printer: str | None) -> str | None:
    name = TYPES.get(str(printer or "").upper().replace("PRUSA", "").strip())
    return f"orca:{name} 0.4 nozzle" if name else None
