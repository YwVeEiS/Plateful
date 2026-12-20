"""Klipper state over Moonraker's WebSocket: subscribe, updates, dropped socket, fallback to HTTP polling.

A fake Moonraker: a real WebSocket server on localhost (JSON-RPC like Moonraker) and the HTTP API
through httpx.MockTransport."""

import asyncio
import copy
import json
import time

import httpx
import websockets

from app.printers import moonraker
from app.printers.moonraker import MoonrakerAdapter

OBJECTS = [
    "print_stats",
    "virtual_sdcard",
    "display_status",
    "heater_bed",
    "webhooks",
    "toolhead",
    "gcode_move",
    "extruder",
    "extruder1",
    "fan",
    "exclude_object",
    "gcode_macro PAUSE",
]


def _status():
    return {
        "print_stats": {"state": "standby", "filename": "", "print_duration": 0, "info": {}, "message": ""},
        "virtual_sdcard": {"progress": 0},
        "webhooks": {"state": "ready", "state_message": ""},
        "toolhead": {"extruder": "extruder", "homed_axes": ""},
        "gcode_move": {"speed_factor": 1.0},
        "heater_bed": {"temperature": 22.0, "target": 0},
        "extruder": {"temperature": 23.0, "target": 0},
        "extruder1": {"temperature": 23.0, "target": 0},
        "fan": {"speed": 0},
    }


class FakeMoonraker:
    def __init__(self, ws: bool = True):
        self.status = _status()
        self.ws_enabled = ws
        self.queries = 0
        self.lists = 0
        self.subscribes: list[dict] = []
        self.conns: list = []
        self.server = None
        self.port = None

    # --- HTTP ---
    async def http(self, req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/printer/objects/list":
            self.lists += 1
            return httpx.Response(200, json={"result": {"objects": OBJECTS}})
        if p == "/printer/objects/query":
            if "configfile" in str(req.url.query):
                return httpx.Response(
                    200,
                    json={"result": {"status": {"configfile": {"settings": {"extruder": {"nozzle_diameter": 0.4}}}}}},
                )
            self.queries += 1
            return httpx.Response(200, json={"result": {"eventtime": 1.0, "status": copy.deepcopy(self.status)}})
        if p == "/server/webcams/list":
            return httpx.Response(200, json={"result": {"webcams": []}})
        if p == "/server/files/metadata":
            return httpx.Response(200, json={"result": {"estimated_time": 1000}})
        return httpx.Response(404)

    # --- WebSocket ---
    async def ws_handler(self, ws):
        if not self.ws_enabled:
            await ws.close(1011, "off")
            return
        self.conns.append(ws)
        try:
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("method") == "printer.objects.subscribe":
                    objs = msg["params"]["objects"]
                    self.subscribes.append(objs)
                    snap = {o: copy.deepcopy(v) for o, v in self.status.items() if o in objs}
                    await ws.send(
                        json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"eventtime": 1.0, "status": snap}})
                    )
        except websockets.ConnectionClosed:
            pass
        finally:
            if ws in self.conns:
                self.conns.remove(ws)

    async def start(self):
        self.server = await websockets.serve(self.ws_handler, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()

    async def push(self, diff: dict):
        """Change the printer and notify like Moonraker (only the changed fields)."""
        for o, f in diff.items():
            self.status.setdefault(o, {}).update(f)
        for ws in list(self.conns):
            await ws.send(json.dumps({"jsonrpc": "2.0", "method": "notify_status_update", "params": [diff, 2.0]}))

    async def notify(self, method: str):
        for ws in list(self.conns):
            await ws.send(json.dumps({"jsonrpc": "2.0", "method": method}))

    async def drop(self):
        for ws in list(self.conns):
            await ws.close()


async def _until(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        await asyncio.sleep(0.01)
    return False


async def _adapter(fake: FakeMoonraker, interval: float = 5):
    changes = []

    async def on_change(_pid):
        changes.append(time.monotonic())

    a = MoonrakerAdapter({"id": 1, "host": "127.0.0.1", "port": fake.port or 1, "model": "voron"}, on_change)
    a.client = httpx.AsyncClient(transport=httpx.MockTransport(fake.http), base_url="http://fake")
    a._interval = lambda: interval  # noqa: SLF001
    a.task = asyncio.create_task(a._loop())  # noqa: SLF001
    return a, changes


def _fast_backoff(monkeypatch, start=0.05):
    monkeypatch.setattr(moonraker, "WS_BACKOFF_MIN", start)
    monkeypatch.setattr(moonraker, "WS_OPEN_TIMEOUT", 1)


def test_subscribe_takes_the_snapshot_without_polling(monkeypatch):
    _fast_backoff(monkeypatch)

    async def run():
        fake = FakeMoonraker()
        await fake.start()
        a, _ = await _adapter(fake)
        try:
            assert await _until(lambda: a.link == "ws" and a.state["status"] == "idle")
            sub = fake.subscribes[0]
            # the same objects and fields as the HTTP query, plus what discovery found
            assert sub["toolhead"] == ["extruder", "homed_axes"] and sub["gcode_move"] == ["speed_factor"]
            assert "extruder1" in sub and "fan" in sub and "exclude_object" in sub and sub["print_stats"] is None
            assert a.state["temps"]["nozzle"] == [{"cur": 23, "target": 0}, {"cur": 23, "target": 0}]
            assert a.state["nozzle"] == {"diameter": "0.4", "type": None}
            assert len(a.state["tools"]) == 2
            await asyncio.sleep(0.2)
            assert fake.queries == 0  # no HTTP polling while the socket delivers
        finally:
            await a.stop()
            await fake.stop()

    asyncio.run(run())


def test_update_arrives_at_once_and_keeps_the_other_fields(monkeypatch):
    _fast_backoff(monkeypatch)

    async def run():
        fake = FakeMoonraker()
        await fake.start()
        a, _ = await _adapter(fake)
        try:
            assert await _until(lambda: a.link == "ws")
            t0 = time.monotonic()
            await fake.push(
                {
                    "print_stats": {
                        "state": "printing",
                        "filename": "plateful/Cube.gcode",
                        "print_duration": 100,
                        "info": {"current_layer": 3, "total_layer": 50},
                    },
                    "virtual_sdcard": {"progress": 0.1},
                    "extruder": {"target": 220},
                }
            )
            assert await _until(lambda: a.state["status"] == "printing")
            assert time.monotonic() - t0 < 0.5  # polling would take up to 5 s
            st = a.state
            assert st["job_name"] == "Cube" and st["layer"] == 3 and st["layers"] == 50
            assert st["remaining"] == 900  # metadata over HTTP as before
            assert st["temps"]["nozzle"][0] == {"cur": 23, "target": 220}  # temperature kept from the snapshot
            assert st["temps"]["bed"] == {"cur": 22, "target": 0}
            await fake.push({"print_stats": {"state": "paused", "message": "Filament runout"}})
            assert await _until(lambda: a.state["status"] == "paused")
            assert a.state["message"] == "Filament runout" and a.state["layer"] == 3
            assert fake.queries == 0
        finally:
            await a.stop()
            await fake.stop()

    asyncio.run(run())


def test_dropped_socket_falls_back_to_http_and_resyncs(monkeypatch):
    _fast_backoff(monkeypatch, start=0.3)

    async def run():
        fake = FakeMoonraker()
        await fake.start()
        a, _ = await _adapter(fake, interval=0.05)
        try:
            assert await _until(lambda: a.link == "ws")
            fake.ws_enabled = False  # the next attempts are refused
            await fake.drop()
            assert await _until(lambda: a.link == "http" and fake.queries > 0)
            # while the socket is gone, HTTP polling sees the changes
            fake.status["print_stats"].update({"state": "printing", "info": {"current_layer": 1}})
            assert await _until(lambda: a.state["status"] == "printing")
            # a change while nothing listens …
            fake.ws_enabled = True
            fake.status["print_stats"].update({"state": "paused", "message": "M600"})
            fake.status["heater_bed"].update({"temperature": 60.0, "target": 60})
            # … the new subscription brings it as a full snapshot
            assert await _until(lambda: a.link == "ws" and len(fake.subscribes) == 2, timeout=5)
            assert await _until(lambda: a.state["status"] == "paused")
            assert a.state["temps"]["bed"] == {"cur": 60, "target": 60}
            polled = fake.queries
            await asyncio.sleep(0.3)
            assert fake.queries == polled  # polling stopped again
        finally:
            await a.stop()
            await fake.stop()

    asyncio.run(run())


def test_without_websocket_it_polls_and_backs_off(monkeypatch):
    _fast_backoff(monkeypatch, start=0.1)

    async def run():
        fake = FakeMoonraker(ws=False)
        await fake.start()
        a, _ = await _adapter(fake, interval=0.05)
        try:
            assert await _until(lambda: a.state["status"] == "idle" and fake.queries >= 3)
            assert a.link == "http"
            fake.status["print_stats"]["state"] = "printing"
            fake.status["print_stats"]["info"] = {"current_layer": 2}
            assert await _until(lambda: a.state["status"] == "printing")
            await asyncio.sleep(0.5)
            assert a._ws_backoff > 0.4  # noqa: SLF001 – doubled after every failed attempt
        finally:
            await a.stop()
            await fake.stop()

    asyncio.run(run())


def test_no_moonraker_at_all_goes_offline(monkeypatch):
    _fast_backoff(monkeypatch)

    async def run():
        fake = FakeMoonraker()
        fake.port = 1  # nothing listens there

        async def down(_req):
            raise httpx.ConnectError("refused")

        fake.http = down
        a, _ = await _adapter(fake, interval=0.05)
        a.state["status"] = "idle"
        try:
            assert await _until(lambda: a.state["status"] == "offline")
            assert a.link is None
        finally:
            await a.stop()

    asyncio.run(run())


def test_klipper_restart_discovers_and_subscribes_again(monkeypatch):
    _fast_backoff(monkeypatch)

    async def run():
        fake = FakeMoonraker()
        await fake.start()
        a, _ = await _adapter(fake, interval=0.05)
        try:
            assert await _until(lambda: a.link == "ws")
            assert fake.lists == 1
            OBJECTS.append("extruder2")  # e.g. a changed config
            fake.status["extruder2"] = {"temperature": 25.0, "target": 0}
            await fake.notify("notify_klippy_disconnected")
            assert await _until(lambda: len(fake.subscribes) == 2)
            assert fake.lists == 2 and "extruder2" in fake.subscribes[1]
            assert await _until(lambda: len(a.state["temps"]["nozzle"]) == 3)
        finally:
            OBJECTS.remove("extruder2")
            await a.stop()
            await fake.stop()

    asyncio.run(run())


def test_refill_decision_still_runs_without_updates(monkeypatch):
    """The U1 waits for someone after REFILL_DECIDE_S: the state must change even when Klipper sends nothing."""
    _fast_backoff(monkeypatch)

    async def run():
        fake = FakeMoonraker()
        fake.status.update(
            {
                "print_stats": {
                    "state": "paused",
                    "filename": "plateful/B.gcode",
                    "print_duration": 10,
                    "info": {"current_layer": 5},
                    "message": "",
                    "exception": {"id": 523, "index": 1, "code": 0, "message": "e1 runout"},
                },
                "print_task_config": {
                    "filament_type": ["PLA", "PLA"],
                    "filament_vendor": ["X", "X"],
                    "filament_sub_type": ["", ""],
                    "filament_color_rgba": ["FFFFFFFF"] * 2,
                    "extruders_replenished": [0, 1],
                    "auto_replenish_filament": True,
                },
                "machine_state_manager": {"action_code": 0},
                "filament_feed left": {
                    "extruder0": {"channel_state": "load_finish", "filament_detected": True},
                    "extruder1": {"channel_state": "runout", "filament_detected": False},
                },
            }
        )
        OBJECTS.extend(["print_task_config", "machine_state_manager"])
        await fake.start()
        a, _ = await _adapter(fake, interval=0.05)
        try:
            assert await _until(lambda: a.link == "ws" and a.state.get("stage") == "refilling")
            a._paused_at -= moonraker.REFILL_DECIDE_S + 5  # noqa: SLF001 – the printer waited that long
            assert await _until(lambda: a.state["status"] == "paused")
        finally:
            del OBJECTS[-2:]
            await a.stop()
            await fake.stop()

    asyncio.run(run())


def test_current_temperatures_at_the_polling_rate_targets_at_once(monkeypatch):
    """Klipper sends temperatures four times a second: only the current values are held back to the
    polling rate, so the live channel isn't busier than with polling."""
    _fast_backoff(monkeypatch)

    async def run():
        fake = FakeMoonraker()
        await fake.start()
        a, changes = await _adapter(fake, interval=0.6)
        try:
            assert await _until(lambda: a.link == "ws")
            await asyncio.sleep(0.7)  # one tick after the snapshot
            n = len(changes)
            t0 = time.monotonic()
            await fake.push({"extruder": {"temperature": 30.0}})
            await asyncio.sleep(0.1)
            await fake.push({"extruder": {"temperature": 31.0}})
            await asyncio.sleep(0.1)
            assert a.state["temps"]["nozzle"][0]["cur"] in (23, 30)  # held back (or the first, at the tick)
            assert await _until(lambda: a.state["temps"]["nozzle"][0]["cur"] == 31, timeout=1.5)
            assert len(changes) - n <= 2 and time.monotonic() - t0 > 0.15
            await asyncio.sleep(0.05)
            t1 = time.monotonic()
            await fake.push({"heater_bed": {"target": 60}})
            assert await _until(lambda: a.state["temps"]["bed"]["target"] == 60)
            assert time.monotonic() - t1 < 0.3  # a target is no noise
        finally:
            await a.stop()
            await fake.stop()

    asyncio.run(run())


def test_active_tool_follows_the_toolhead_extruder(monkeypatch):
    """Two extruders: active_tool is the index of the extruder on the toolhead (the card shows its nozzle)."""
    _fast_backoff(monkeypatch)

    async def run():
        fake = FakeMoonraker()
        await fake.start()
        a, _ = await _adapter(fake)
        try:
            assert await _until(lambda: a.link == "ws")
            assert await _until(lambda: a.state.get("active_tool") == 0)
            assert len(a.state["temps"]["nozzle"]) == 2
            await fake.push({"toolhead": {"extruder": "extruder1"}})
            assert await _until(lambda: a.state.get("active_tool") == 1)
        finally:
            await a.stop()
            await fake.stop()

    asyncio.run(run())


def test_hanging_socket_after_wifi_drop_goes_offline_and_comes_back(monkeypatch):
    """Wi-Fi gone: the socket doesn't close, it just goes silent (no pongs), and HTTP fails. The keepalive gives
    the socket up, the printer goes offline; once the network is back it is found again without a restart."""
    _fast_backoff(monkeypatch)
    monkeypatch.setattr(moonraker, "WS_PING_INTERVAL", 0.2)
    monkeypatch.setattr(moonraker, "WS_PING_TIMEOUT", 0.2)

    async def run():
        fake = FakeMoonraker()
        await fake.start()
        http = fake.http

        async def no_network(_req):
            raise httpx.ConnectError("No route to host")

        a, _ = await _adapter(fake, interval=0.05)
        try:
            assert await _until(lambda: a.link == "ws" and a.state["status"] == "idle")
            # network gone: the open socket hangs (nothing read, so no pong), new attempts and HTTP fail
            frozen = list(fake.conns)
            for ws in frozen:
                ws.transport.pause_reading()
            fake.ws_enabled = False
            fake.http = no_network
            old = a.client
            a.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: fake.http(r)), base_url="http://fake")
            await old.aclose()
            assert await _until(lambda: a.state["status"] == "offline", timeout=8)
            await asyncio.sleep(0.3)
            assert a.state["status"] == "offline"
            # network back
            fake.http = http
            fake.ws_enabled = True
            assert await _until(lambda: a.link == "ws" and a.state["status"] == "idle", timeout=8)
            assert fake.lists >= 2  # discovered again after being offline
            for ws in frozen:
                ws.transport.abort()  # the server side of the dead connection (else stop() waits for it)
        finally:
            await a.stop()
            await fake.stop()

    asyncio.run(run())
