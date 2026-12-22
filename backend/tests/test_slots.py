"""Filament per slot set by hand (printers/slots.py, PUT/DELETE /api/printers/{id}/slots/{index})."""

import asyncio
import json

import pytest

from app import db
from app.printers import slots
from app.printers.base import Adapter, PrinterError, empty_state
from app.printers.manager import manager

UNKNOWN = {"index": 0, "label": "A1", "type": None, "color": None, "empty": False, "uuid": None}
ENTRY = {"type": "PETG", "color": "#00FF00", "sub_type": None, "vendor": None, "profile": None, "fp": "|"}


def test_unknown_slot_gets_the_entry():
    tools, kept, changed = slots.reconcile([UNKNOWN], {"0": ENTRY})
    assert tools[0]["type"] == "PETG" and tools[0]["color"] == "#00FF00" and tools[0]["manual"]
    assert kept == {"0": ENTRY} and not changed


def test_other_spool_drops_the_entry():
    for t in (
        dict(UNKNOWN, empty=True),
        dict(UNKNOWN, uuid="ABC123", type="PLA", color="#FF0000"),
        dict(UNKNOWN, type="ABS", color="#000000"),
    ):
        tools, kept, changed = slots.reconcile([t], {"0": ENTRY})
        assert kept == {} and changed and not tools[0].get("manual"), t


def test_printer_takes_over_the_entry():
    # written to the printer: it now reports the same type and colour itself
    entry = dict(ENTRY, profile={"name": "Generic PETG"})
    tools, kept, changed = slots.reconcile([dict(UNKNOWN, type="PETG", color="#00FF00")], {"0": entry})
    assert changed and kept["0"]["fp"] == "PETG|#00FF00" and kept["0"]["profile"] == {"name": "Generic PETG"}
    assert tools[0]["profile"] == {"name": "Generic PETG"}


def test_slots_not_reported_stay():
    assert slots.reconcile([], {"0": ENTRY}) == ([], {"0": ENTRY}, False)
    tools, kept, changed = slots.reconcile([dict(UNKNOWN, index=1)], {"0": ENTRY})
    assert kept == {"0": ENTRY} and not changed


def test_bambu_slot_without_chip_is_not_empty():
    from app.printers.bambu import BambuAdapter

    a = BambuAdapter({"id": 1, "model": "bambu_p1s", "host": "127.0.0.1"}, lambda *a: None)
    st = a._normalize(
        {
            "ams": {
                "tray_exist_bits": "3",
                "ams": [
                    {
                        "id": "0",
                        "tray": [
                            {"id": "0", "tray_type": "PLA", "tray_color": "FF0000FF"},
                            {"id": "1", "tray_type": ""},
                            {"id": "2"},
                            {"id": "3"},
                        ],
                    }
                ],
            }
        }
    )
    assert [t["empty"] for t in st["tools"]] == [False, False, True, True]
    assert st["tools"][1]["detected"] and st["tools"][1]["type"] is None


def test_payloads():
    entry = dict(ENTRY, type="PLA-CF", color="#123ABC")
    p = slots.bambu_payload(5, entry, {}, "7")["print"]
    assert (p["command"], p["ams_id"], p["tray_id"], p["tray_info_idx"]) == ("ams_filament_setting", 1, 1, "GFL99")
    assert p["tray_color"] == "123ABCFF" and (p["nozzle_temp_min"], p["nozzle_temp_max"]) == (190, 230)
    ext = slots.bambu_payload(254, entry, {"bambu_id": "GFA00", "temp_min": "200", "temp_max": "220"}, "8")["print"]
    assert (ext["ams_id"], ext["tray_id"], ext["tray_info_idx"], ext["nozzle_temp_max"]) == (255, 254, "GFA00", 220)
    b = slots.u1_body(2, dict(ENTRY, vendor="Sunlu"), {})
    assert b["channel"] == 2 and b["info"]["MAIN_TYPE"] == "PETG" and b["info"]["RGB_1"] == 0x00FF00
    assert b["info"]["VENDOR"] == "Sunlu" and b["info"]["BED_TEMP"] == 70


class FakePrinter(Adapter):
    protocol = "bambu"

    def __init__(self, row, tools, fail=None):
        super().__init__(row, self._noop)
        self.sent, self.fail = [], fail
        self.reported_tools = tools
        self.state = {**empty_state(), "status": "idle", "tools": tools}

    async def _noop(self, pid):
        return None

    async def set_filament(self, index, entry, info):
        if self.fail:
            raise PrinterError(self.fail)
        self.sent.append((index, entry["type"], entry["color"]))


@pytest.fixture()
def printer(client, admin):
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('P', 'm', 'bambu', 'x')"
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    row = {"id": pid, "name": "P", "model": "m", "protocol": "bambu", "host": "x", "settings": {}}
    manager.rows[pid] = row
    manager.adapters[pid] = FakePrinter(row, [UNKNOWN, dict(UNKNOWN, index=1, label="A2", empty=True)])
    yield pid
    manager.adapters.clear()
    manager.rows.clear()


def _saved(pid):
    conn = db.connect()
    try:
        return json.loads(conn.execute("SELECT settings FROM printers WHERE id = ?", (pid,)).fetchone()[0]).get("slots")
    finally:
        conn.close()


def test_api_set_and_reset(client, printer):
    r = client.put(f"/api/printers/{printer}/slots/0", json={"type": "petg", "color": "00ff00"})
    assert r.status_code == 200, r.text
    assert r.json()["printer"] == "ok"
    t = r.json()["state"]["state"]["tools"][0]
    assert t["type"] == "PETG" and t["color"] == "#00FF00" and t["manual"]
    assert manager.adapters[printer].sent == [(0, "PETG", "#00FF00")]
    assert _saved(printer)["0"]["fp"] == "|"
    # not to the printer
    r = client.put(f"/api/printers/{printer}/slots/1", json={"type": "PLA", "color": "#FFFFFF", "to_printer": False})
    assert r.json()["printer"] is None and len(manager.adapters[printer].sent) == 1
    # another spool in slot 0 → dropped and saved
    a = manager.adapters[printer]
    asyncio.run(a._changed({**a.state, "tools": [dict(UNKNOWN, empty=True), a.reported_tools[1]]}))
    assert "0" not in _saved(printer) and not a.state["tools"][0].get("manual")
    r = client.delete(f"/api/printers/{printer}/slots/1")
    assert r.status_code == 200 and _saved(printer) == {}
    assert client.put(f"/api/printers/{printer}/slots/9", json={"type": "PLA", "color": "#FFFFFF"}).status_code == 404
    assert client.put(f"/api/printers/{printer}/slots/0", json={"type": "P LA", "color": "#FFFFFF"}).status_code == 422


def test_api_printer_cannot_take_it(client, printer):
    manager.adapters[printer].fail = "not_supported"
    r = client.put(f"/api/printers/{printer}/slots/0", json={"type": "PLA", "color": "#FFFFFF"})
    assert r.json()["printer"] == "not_supported"
    assert r.json()["state"]["state"]["tools"][0]["type"] == "PLA"  # kept in Plateful anyway
