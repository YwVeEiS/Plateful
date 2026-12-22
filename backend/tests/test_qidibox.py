"""QIDI Box (experimental): lanes from save_variables + officiall_filas_list.cfg, the value_t mapping at the start.
Unit tests of qidibox.py (based on the tests of community PR #102) and the Moonraker adapter against a fake
Moonraker (WebSocket + HTTP), no real printer."""

import asyncio
import copy

import httpx
import pytest

from app.printers import qidibox
from app.printers.base import PrinterError
from app.printers.moonraker import MoonrakerAdapter

from . import test_moonraker_ws as ws
from .test_moonraker_ws import FakeMoonraker, _adapter, _fast_backoff, _until

FILAS = """[fila1]
filament = PLA
type = PLA
min_temp = 190
[fila40]
type = PETG
[colordict]
1 = #FAFAFA
2 = #060606
3 = not a colour
[vendor_list]
0 = Generic
1 = QIDI
"""


def variables(boxes=2):
    v = {"box_count": boxes, "enable_box": 1, "last_load_slot": "slot0"}
    for i in range(boxes * 4):
        v.update({f"slot{i}": 1, f"filament_slot{i}": 1, f"color_slot{i}": 1, f"vendor_slot{i}": 1})
    v.update({"slot0": 2, "slot5": 0, "filament_slot6": "40", "color_slot6": 2, "color_slot7": 3})
    return v


# --- qidibox.py ------------------------------------------------------------------------------


def test_two_boxes_give_eight_lanes():
    t = qidibox.tools(variables(), qidibox.parse_filas(FILAS))
    assert [x["label"] for x in t] == ["1A", "1B", "1C", "1D", "2A", "2B", "2C", "2D"]
    assert [x["index"] for x in t] == list(range(8))
    assert t[0] == {**t[0], "type": "PLA", "color": "#FAFAFA", "vendor": "QIDI", "loaded": True, "empty": False}
    assert t[1]["loaded"] is None  # in the lane, not in the head: the printer loads it itself
    assert t[5]["empty"] and t[5]["type"] is None and t[5]["color"] is None and not t[5]["detected"]
    assert (t[6]["type"], t[6]["color"], t[6]["loaded"]) == ("PETG", "#060606", None)
    assert t[7]["color"] is None  # unreadable colour in the list


def test_unknown_numbers_and_missing_list():
    t = qidibox.tools({**variables(1), "filament_slot2": 99}, {})
    assert len(t) == 4 and all(x["type"] is None and x["color"] is None for x in t)
    assert not t[2]["empty"]


def test_switched_off_or_missing():
    assert qidibox.box_count({}) == 0
    assert qidibox.box_count({"box_count": 2, "enable_box": 0}) == 0
    assert qidibox.box_count({"box_count": 9, "enable_box": "1"}) == 4
    assert qidibox.box_count(None) == 0
    assert qidibox.tools({"box_count": 1}, {}) == []
    assert qidibox.parse_filas("not a config") == {}


def test_map_commands():
    assert qidibox.map_commands([5, -1, 0]) == [
        "SAVE_VARIABLE VARIABLE=value_t0 VALUE=\"'slot5'\"",
        "SAVE_VARIABLE VARIABLE=value_t2 VALUE=\"'slot0'\"",
    ]
    assert len(qidibox.map_commands(list(range(20)))) == 16


# --- Moonraker adapter -----------------------------------------------------------------------


class FakeQidi(FakeMoonraker):
    """A QIDI Plus4-like Moonraker: save_variables with a box and the filament list as a config file."""

    def __init__(self, box=True, filas=FILAS):
        super().__init__()
        self.status["save_variables"] = {"variables": variables(2) if box else {"some": 1}}
        self.filas = filas
        self.filas_gets = 0
        self.gcodes: list[str] = []
        self.calls: list[str] = []

    async def http(self, req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p != "/printer/objects/query":
            self.calls.append(p)
        if p == "/printer/objects/list":
            return httpx.Response(200, json={"result": {"objects": ws.OBJECTS + ["save_variables"]}})
        if p == qidibox.FILAS_URL:
            self.filas_gets += 1
            return httpx.Response(200, text=self.filas) if self.filas is not None else httpx.Response(404)
        if p == "/printer/gcode/script":
            self.gcodes.append(req.url.params["script"])
            return httpx.Response(200, json={"result": "ok"})
        if p in ("/server/files/upload", "/printer/print/start"):
            return httpx.Response(200, json={"result": "ok"})
        return await super().http(req)


def _run(fake: FakeQidi, body):
    async def run():
        await fake.start()
        a, _ = await _adapter(fake)
        try:
            await body(a)
        finally:
            await a.stop()
            await fake.stop()

    asyncio.run(run())


def test_box_lanes_over_the_websocket(monkeypatch):
    _fast_backoff(monkeypatch)
    fake = FakeQidi()

    async def body(a):
        assert await _until(lambda: a.link == "ws" and len(a.state["tools"]) == 8)
        assert "save_variables" in fake.subscribes[0]
        assert a.state["changer"] == "qidi_box"
        assert (a.state["tools"][0]["label"], a.state["tools"][0]["type"]) == ("1A", "PLA")
        # loading another lane on the printer: the change arrives as an update of save_variables
        v = copy.deepcopy(fake.status["save_variables"]["variables"])
        v.update({"slot0": 1, "slot3": 2, "filament_slot3": 40})
        await fake.push({"save_variables": {"variables": v}})
        assert await _until(lambda: a.state["tools"][3]["loaded"] is True)
        assert a.state["tools"][3]["type"] == "PETG" and a.state["tools"][0]["loaded"] is None
        assert fake.filas_gets == 1  # the list once per connection
        # box switched off on the printer: back to a plain Klipper printer
        await fake.push({"save_variables": {"variables": {**v, "enable_box": 0}}})
        assert await _until(lambda: len(a.state["tools"]) == 2)
        assert a.state["changer"] is None and not a._box  # noqa: SLF001

    _run(fake, body)


def test_without_box_nothing_changes(monkeypatch):
    _fast_backoff(monkeypatch)
    fake = FakeQidi(box=False)

    async def body(a):
        assert await _until(lambda: a.link == "ws" and a.state["status"] == "idle")
        assert [t["label"] for t in a.state["tools"]] == ["1", "2"]  # one per extruder, as before
        assert a.state["changer"] is None and fake.filas_gets == 0

    _run(fake, body)


def test_filament_list_missing_still_shows_lanes(monkeypatch):
    _fast_backoff(monkeypatch)
    fake = FakeQidi(filas=None)

    async def body(a):
        assert await _until(lambda: a.link == "ws" and len(a.state["tools"]) == 8)
        assert all(t["type"] is None for t in a.state["tools"])
        assert not a.state["tools"][0]["empty"] and a.state["tools"][5]["empty"]
        await fake.push({"heater_bed": {"target": 60}})
        assert await _until(lambda: a.state["temps"]["bed"]["target"] == 60)
        assert fake.filas_gets == 1  # not again with every update: after a minute

    _run(fake, body)


def test_start_sets_the_mapping_before_the_print(monkeypatch, tmp_path):
    _fast_backoff(monkeypatch)
    fake = FakeQidi()
    f = tmp_path / "x.gcode"
    f.write_text("G28\n")

    async def body(a):
        assert await _until(lambda: a._box)  # noqa: SLF001
        # lanes set by hand are ignored: the box reports its lanes and can switch them
        a.printer["settings"] = {"lanes": 4}
        assert a._lanes() == 0  # noqa: SLF001
        await a.send_job(f, "x.gcode", [6, -1, 0], True, {})
        assert fake.gcodes == [
            "SAVE_VARIABLE VARIABLE=value_t0 VALUE=\"'slot6'\"",
            "SAVE_VARIABLE VARIABLE=value_t2 VALUE=\"'slot0'\"",
        ]
        start = [
            c for c in fake.calls if c in ("/server/files/upload", "/printer/gcode/script", "/printer/print/start")
        ]
        assert start == [
            "/server/files/upload",
            "/printer/gcode/script",
            "/printer/gcode/script",
            "/printer/print/start",
        ]
        fake.gcodes.clear()
        await a.send_job(f, "x.gcode", [6], False, {})  # only uploading: the mapping stays as it is
        assert fake.gcodes == []

    _run(fake, body)


def test_check_mapping_and_remap(monkeypatch):
    from app import printing
    from app.printers.manager import manager

    a = MoonrakerAdapter({"id": 7, "host": "127.0.0.1", "model": "x", "settings": {"lanes": 4}}, lambda *x: None)
    monkeypatch.setitem(manager.adapters, 7, a)
    assert not printing._can_remap(7)  # noqa: SLF001
    a._box = True  # noqa: SLF001
    assert printing._can_remap(7)  # noqa: SLF001
    a.check_mapping([3, 2, 1, 0])  # any lane, unlike lanes set by hand
    a.check_mapping([0] * 16 + [-1] * 4)  # unused filaments beyond 16 are fine
    with pytest.raises(PrinterError) as e:
        a.check_mapping([0] * 17)
    assert e.value.code == "box_too_many_filaments"
