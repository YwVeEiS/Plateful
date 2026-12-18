"""Automatic refill: the spool runs out, the printer takes the same filament from another slot by itself.

The U1 states follow a real runout (slot 4 → slot 3): Klipper pauses with a runout exception, then resumes
with action code PRINT_REPLENISHING while print_stats still says "paused". Plateful shows an info then,
no pause with "Resume", and sends an info notification instead of "paused"."""

import asyncio

from app import push
from app.printers import moonraker
from app.printers.manager import manager
from app.printers.moonraker import MoonrakerAdapter, refill_candidate, refill_info


def _u1():
    a = MoonrakerAdapter({"id": 1, "host": "127.0.0.1", "model": "snapmaker_u1"}, lambda *x: None)
    a._u1 = True  # noqa: SLF001
    a._extruders = ["extruder", "extruder1", "extruder2", "extruder3"]  # noqa: SLF001
    return a


def _ptc(
    replenished=(0, 1, 2, 3),
    auto=True,
    colors=("F7E6DEFF", "D1D3D5FF", "212721FF", "212721FF"),
    vendors=("Bambu Lab", "Bambu Lab", "Anycubic", "Anycubic"),
    ignore_color=False,
):
    return {
        "filament_type": ["PLA"] * 4,
        "filament_vendor": list(vendors),
        "filament_sub_type": ["Basic", "Basic", "", ""],
        "filament_color_rgba": list(colors),
        "extruders_replenished": list(replenished),
        "auto_replenish_filament": auto,
        "replenish_ignore_color": ignore_color,
    }


def _feed(empty=3):
    return {
        i: {
            "module_exist": True,
            "disable_auto": False,
            "filament_detected": i != empty,
            "channel_state": "load_finish" if i != empty else "runout",
        }
        for i in range(4)
    }


def _status(state="paused", action=0, runout=3, ptc=None, extruder="extruder3"):
    exc = (
        {"id": 523, "index": runout, "code": 0, "message": "e3_filament runout", "level": 2}
        if runout is not None
        else {}
    )
    feed = _feed()
    return {
        "print_stats": {
            "state": state,
            "filename": "plateful/Bridge.gcode",
            "print_duration": 1200,
            "info": {"current_layer": 12, "total_layer": 79},
            "exception": exc,
            "message": "",
        },
        "virtual_sdcard": {"progress": 0.25},
        "webhooks": {"state": "ready"},
        "toolhead": {"extruder": extruder, "homed_axes": "xyz"},
        "print_task_config": ptc or _ptc(),
        "machine_state_manager": {"main_state": 1, "action_code": action},
        "filament_feed left": {"extruder0": feed[0], "extruder1": feed[1]},
        "filament_feed right": {"extruder2": feed[2], "extruder3": feed[3]},
    }


def _norm(a, s):
    a._meta["plateful/Bridge.gcode"] = {}  # noqa: SLF001 – no metadata request
    return asyncio.run(a._normalize(s))  # noqa: SLF001


def test_runout_before_the_printer_decides_is_an_info():
    st = _norm(_u1(), _status(action=0))
    assert st["status"] == "printing" and st["stage"] == "refilling"
    assert st["refill"] == {"from": "4", "to": "3"}
    assert not st["message"]


def test_replenishing_is_an_info_with_the_new_slot():
    st = _norm(_u1(), _status(action=131, ptc=_ptc(replenished=(0, 1, 2, 2)), extruder="extruder2"))
    assert st["status"] == "printing" and st["stage"] == "refilling"
    assert st["refill"] == {"from": "4", "to": "3"}
    assert st["refills"] == [{"from": "4", "to": "3"}]


def test_after_the_refill_the_print_remembers_it():
    st = _norm(
        _u1(),
        _status(state="printing", action=0, runout=None, ptc=_ptc(replenished=(0, 1, 2, 2)), extruder="extruder2"),
    )
    assert st["status"] == "printing" and st["stage"] is None and "refill" not in st
    assert st["refills"] == [{"from": "4", "to": "3"}]


def test_no_matching_slot_stays_a_pause():
    # slot 3 has another colour: the printer cannot refill, someone has to come
    ptc = _ptc(colors=("F7E6DEFF", "D1D3D5FF", "FF0000FF", "212721FF"))
    st = _norm(_u1(), _status(action=0, ptc=ptc))
    assert st["status"] == "paused" and "refill" not in st
    assert st["message"] == "e3_filament runout"


def test_refill_switched_off_stays_a_pause():
    st = _norm(_u1(), _status(action=0, ptc=_ptc(auto=False)))
    assert st["status"] == "paused"


def test_printer_found_nothing_after_a_while_is_a_pause(monkeypatch):
    a = _u1()
    clock = [1000.0]
    monkeypatch.setattr(moonraker.time, "monotonic", lambda: clock[0])
    assert _norm(a, _status(action=0))["status"] == "printing"
    clock[0] += moonraker.REFILL_DECIDE_S + 1
    assert _norm(a, _status(action=0))["status"] == "paused"


def test_a_normal_pause_is_still_a_pause():
    st = _norm(_u1(), _status(action=0, runout=None))
    assert st["status"] == "paused" and "refill" not in st


def test_candidate_rules():
    ptc, feed = _ptc(), _feed()
    assert refill_candidate(3, ptc, feed) == 2
    # same slot refilled by hand: the printer loads it again
    feed[3]["filament_detected"] = True
    assert refill_candidate(3, ptc, feed) == 3
    # other vendor: no
    assert refill_candidate(3, _ptc(vendors=("A", "B", "C", "D")), _feed()) is None
    # any colour allowed: nearest slot of the same filament
    assert refill_candidate(3, _ptc(colors=("1", "2", "3", "4"), ignore_color=True), _feed()) == 2
    # the matching slot is neither loaded nor ready
    feed = _feed()
    feed[2] = {"module_exist": True, "disable_auto": False, "filament_detected": False, "channel_state": "runout"}
    assert refill_candidate(3, _ptc(), feed) is None


def test_refill_info_without_exception_uses_the_replenished_table():
    info = refill_info({"exception": {}}, {"action_code": 131}, _ptc(replenished=(0, 1, 2, 2)), _feed(), 0)
    assert info == {"from": "4", "to": "3"}


def _bambu():
    from app.printers.bambu import BambuAdapter

    return BambuAdapter({"id": 2, "model": "bambu_p1s", "host": "127.0.0.1"}, lambda *a: None)


def _bambu_state(gs="RUNNING", stg=0, tray=0):
    trays = [{"id": str(i), "tray_type": "PLA", "tray_color": "000000FF"} for i in range(4)]
    return {
        "gcode_state": gs,
        "stg_cur": stg,
        "layer_num": 30,
        "total_layer_num": 100,
        "ams": {"ams": [{"id": "0", "tray": trays}], "tray_now": str(tray), "tray_exist_bits": "f"},
    }


def test_bambu_backup_spool_is_an_info():
    a = _bambu()
    st = a._normalize(_bambu_state(stg=6, tray=0))  # noqa: SLF001
    assert st["status"] == "printing" and st["stage"] == "refilling" and st["refill"] == {"from": "A1", "to": None}
    st = a._normalize(_bambu_state(stg=6, tray=2))  # noqa: SLF001
    assert st["refill"] == {"from": "A1", "to": "A3"}
    st = a._normalize(_bambu_state(stg=0, tray=2))  # noqa: SLF001
    assert st["stage"] is None and st["refills"] == [{"from": "A1", "to": "A3"}]
    assert "refills" not in a._normalize(_bambu_state(gs="FINISH"))  # noqa: SLF001


def test_bambu_runout_that_pauses_stays_a_pause():
    st = _bambu()._normalize(_bambu_state(gs="PAUSE", stg=6))  # noqa: SLF001
    assert st["status"] == "paused" and st["stage"] == "runout" and "refill" not in st


def test_refill_sends_an_info_not_a_pause(client, admin, monkeypatch):
    monkeypatch.setattr(push, "public_key", lambda: None)
    manager.rows[7] = {"name": "U1"}
    try:
        printing = {"status": "printing", "stage": None, "job_name": "Bridge"}
        refill = {"status": "printing", "stage": "refilling", "refill": {"from": "4", "to": "3"}, "job_name": "Bridge"}
        asyncio.run(push.on_printer_change(7, printing, refill))
        asyncio.run(push.on_printer_change(7, refill, refill | {"refill": {"from": "4", "to": "3"}}))  # once only
        asyncio.run(push.on_printer_change(7, refill, printing))  # back to printing: nothing
    finally:
        manager.rows.pop(7)
    notes = client.get("/api/push/notices", params={"after": 0}).json()["notices"]
    assert [(n["kind"], n["title"]) for n in notes] == [("refill", "U1: Filament wird nachgeladen")]
    assert notes[0]["body"] == (
        "Die Spule in Slot 4 ist leer. Der Drucker nimmt jetzt das gleiche Filament aus Slot 3 "
        "und druckt von selbst weiter. Du musst nichts tun."
    )


def test_refill_preference_exists():
    assert "refill" in push.KINDS
