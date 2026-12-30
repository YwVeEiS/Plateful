"""The MCP server (mcp/plateful_mcp.py): spool swaps and the "shared_slot" warning in what slice and send_to_printer
return, against a fake API."""

import importlib.util
from pathlib import Path

import pytest

MCP = Path(__file__).resolve().parents[2] / "mcp" / "plateful_mcp.py"


@pytest.fixture()
def mcp(monkeypatch):
    spec = importlib.util.spec_from_file_location("plateful_mcp", MCP)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    calls = []
    replies = {}

    def call(method, path, body=None, **kw):
        calls.append((method, path, body))
        r = replies[(method, path)]
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(mod.api, "call", call)
    mod.calls, mod.replies = calls, replies
    return mod


PRINTER = {"state": {"tools": [{"index": i, "label": f"T{i + 1}"} for i in range(4)]}}
WARNING = {"code": "shared_slot", "slots": [{"tool": 3, "filaments": [[0], [4]], "colors": ["#000000", "#FF0000"]}]}


def done(warnings=None):
    return {
        "id": 7,
        "status": "done",
        "params": {"mapping": [3, 0, 1, 2, 3]},
        "result": {"seconds": 600, "grams_total": 12, "warnings": warnings or []},
    }


def test_slice_asks_for_swaps_by_default_and_shows_the_plan(mcp):
    plan = {
        "swaps": [{"n": 1, "tool": 3, "pause": 40, "from_color": "#000000", "to_color": "#FF0000", "live": False}],
        "conflicts": [],
        "start": [{"tool": 3, "color": "#000000", "ok": True}],
    }
    mcp.replies[("POST", "/slices")] = done()
    mcp.replies[("GET", "/slices/7/swaps")] = {"plan": plan, "suggestion": None}
    mcp.replies[("GET", "/printers/2")] = PRINTER
    out = mcp.t_slice({"file_id": 1, "printer_id": 2, "mapping": [3, 0, 1, 2, 3]})
    assert mcp.calls[0][2]["swap"] is True
    (s,) = out["swap_plan"]["swaps"]
    assert s == {
        "n": 1,
        "pause_at_layer": 40,
        "tool_index": 3,
        "slot": "T4",
        "from_color": "#000000",
        "to_color": "#FF0000",
        "type": None,
        "swap_while_printing": False,
    }
    assert out["swap_plan"]["conflicts"] == [] and "warnings" not in out
    assert out["swap_plan"]["start"] == [{"tool_index": 3, "slot": "T4", "needs_color": "#000000", "loaded_ok": True}]


def test_slice_without_swap_warns(mcp):
    mcp.replies[("POST", "/slices")] = done([WARNING])
    mcp.replies[("GET", "/slices/7/swaps")] = {"plan": None, "suggestion": None}
    mcp.replies[("GET", "/printers/2")] = mcp.ApiError(404, "gone")  # no labels: index + 1
    out = mcp.t_slice({"file_id": 1, "printer_id": 2, "mapping": [3, 0, 1, 2, 3], "swap": False})
    assert mcp.calls[0][2]["swap"] is False
    assert "swap_plan" not in out
    (w,) = out["warnings"]
    assert "slot 4: #000000, #FF0000" in w


def test_slice_tool_schema_has_swap(mcp):
    _, desc, schema = mcp.TOOLS["slice"]
    assert schema["properties"]["swap"]["default"] is True and "swap" in desc


def test_send_lists_swaps_and_warnings(mcp):
    mcp.replies[("POST", "/jobs")] = {
        "id": 5,
        "status": "queued",
        "printer_id": 2,
        "name": "frog",
        "options": {"swaps": [{"n": 1, "tool": 3, "pause": 40, "from_color": "#000000", "to_color": "#FF0000"}]},
        "warnings": [WARNING],
    }
    mcp.replies[("GET", "/printers/2")] = PRINTER
    out = mcp.t_send({"slice_id": 7, "action": "queue"})
    assert out["swaps"][0]["pause_at_layer"] == 40 and out["swaps"][0]["slot"] == "T4"
    assert out["swaps"][0]["tool_index"] == 3
    (w,) = out["warnings"]
    assert "slot T4: #000000, #FF0000" in w


def test_slice_tells_about_an_unsuitable_plate(mcp):
    mcp.replies[("POST", "/slices")] = done([{"code": "bed_unsuitable", "filaments": [0], "plate": "supertack"}])
    mcp.replies[("GET", "/slices/7/swaps")] = {"plan": None, "suggestion": None}
    mcp.replies[("GET", "/printers/2")] = PRINTER
    out = mcp.t_slice({"file_id": 1, "printer_id": 2, "mapping": [3, 0, 1, 2, 3], "swap": False})
    (w,) = out["warnings"]
    assert "filament 1" in w and "supertack plate as unsuitable" in w
