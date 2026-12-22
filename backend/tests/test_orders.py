"""Queue across printers (feature 8): colour matching, choosing a printer, slicing for it, starting, wishes."""

import asyncio
import json

import pytest
from fastapi import HTTPException

from app import db, dispatch, orders, printing, push
from app.printers import matching
from app.printers.manager import manager

from .fakes import ProtocolCaps

RED = "#E02020"
DARK_RED = "#B01818"
WHITE = "#FFFFFF"


# --- Colour matching (printers/matching.py) --------------------------------------------------


def _t(index, type_, color, **kw):
    return {"index": index, "type": type_, "color": color, **kw}


def test_color_modes():
    tools = [_t(0, "PLA", WHITE), _t(1, "PLA", DARK_RED)]
    want = [{"type": "PLA", "color": RED}]
    assert matching.fit(want, tools, "similar") == ([1], pytest.approx(matching.color_distance(RED, DARK_RED)))
    assert matching.fit(want, tools, "exact") is None
    assert matching.fit(want, [_t(3, "PLA", "#E12121")], "exact")[0] == [3]
    assert matching.fit(want, tools, "any")[1] == 0.0
    # orange is not "similar" to red
    assert matching.fit(want, [_t(0, "PLA", "#FF8000")], "similar") is None


def test_material_must_match():
    tools = [_t(0, "PETG", RED), _t(1, "PET", WHITE)]
    assert matching.fit([{"type": "PLA", "color": RED}], tools, "any") is None
    # PET counts as PETG, the first word decides ("PLA Silk" is PLA)
    assert matching.fit([{"type": "PETG", "color": WHITE}], tools, "similar")[0] == [1]
    assert matching.fit([{"type": "PLA", "color": RED}], [_t(4, "PLA Silk", RED)], "exact")[0] == [4]
    # no colour or no material wished: only the other one counts
    assert matching.fit([{"type": "PETG", "color": None}], tools, "exact")[0] in ([0], [1])
    assert matching.fit([{"type": None, "color": WHITE}], tools, "similar")[0] == [1]


def test_unusable_and_unknown_tools():
    want = [{"type": "PLA", "color": RED}]
    assert matching.fit(want, [_t(0, "PLA", RED, empty=True)], "any") is None
    assert matching.fit(want, [_t(0, "PLA", RED, loaded=False)], "similar") is None  # U1: not fed in
    unknown = [_t(0, None, None)]
    assert matching.fit(want, unknown, "similar") is None
    assert matching.fit(want, unknown, "any") == ([0], 0.0)
    # printer without any tool information: only "any"
    assert matching.fit(want, [], "any") == ([0], 0.0)
    assert matching.fit(want, [], "similar") is None


def test_multi_colour_skips_external_spool():
    tools = [_t(254, "PLA", RED), _t(0, "PLA", "#C02020"), _t(1, "PLA", WHITE)]
    two = [{"type": "PLA", "color": RED}, {"type": "PLA", "color": WHITE}]
    assert matching.fit(two, tools, "similar")[0] == [0, 1]
    assert matching.fit(two[:1], tools, "exact")[0] == [254]


def test_missing_names_the_filament():
    tools = [_t(0, "PLA", RED)]
    assert matching.missing([{"type": "PLA", "color": RED}, {"type": "PETG", "color": WHITE}], tools, "similar") == {
        "type": "PETG",
        "color": WHITE,
    }
    assert matching.missing([{"type": "PLA", "color": RED}], tools, "similar") is None
    assert matching.needs_hardened("PA-CF") and matching.needs_hardened("PET-CF") and not matching.needs_hardened("PLA")


# --- Fixtures ------------------------------------------------------------------------------------


class FakeAdapter(ProtocolCaps):
    def __init__(self, status="idle", tools=(), job_file=None):
        self.state = {"status": status, "tools": list(tools), "job_file": job_file, "nozzle": None}

    def camera(self):
        return None


@pytest.fixture()
def farm(client, admin, monkeypatch):
    """Two printers (U1 with red PLA, P1S with white PLA), a model file, no real slicing or notifications."""
    dispatch.enabled = False
    conn = db.connect()
    try:
        ids = {}
        for name, model, proto in (("U1", "snapmaker_u1", "moonraker"), ("P1S", "bambu_p1s", "bambu")):
            ids[name] = conn.execute(
                "INSERT INTO printers(name, model, protocol, host) VALUES (?,?,?,'x')", (name, model, proto)
            ).lastrowid
        conn.execute(
            "INSERT INTO files(id, user_id, name, ext, size, sha256, analysis) VALUES "
            "(1, ?, 'Halter.stl', '.stl', 1, 'x', ?)",
            (admin["id"], json.dumps({"filaments": [{"color": None, "type": None}], "plates": []})),
        )
        conn.execute(
            "INSERT INTO files(id, user_id, name, ext, size, sha256, analysis) VALUES "
            "(2, ?, 'Set.3mf', '.3mf', 1, 'y', ?)",
            (
                admin["id"],
                json.dumps(
                    {"filaments": [{"color": RED, "type": "PLA"}], "plates": [{"index": 1}, {"index": 2}, {"index": 3}]}
                ),
            ),
        )
    finally:
        conn.close()
    u1, p1s = ids["U1"], ids["P1S"]
    manager.adapters[u1] = FakeAdapter(tools=[_t(0, "PLA", RED), _t(1, "PLA", "#202020")])
    manager.adapters[p1s] = FakeAdapter(tools=[_t(0, "PLA", WHITE)])
    manager.rows[u1] = {
        "id": u1,
        "name": "U1",
        "model": "snapmaker_u1",
        "protocol": "moonraker",
        "host": "x",
        "settings": {},
    }
    manager.rows[p1s] = {
        "id": p1s,
        "name": "P1S",
        "model": "bambu_p1s",
        "protocol": "bambu",
        "host": "x",
        "settings": {},
    }
    beds = {"snapmaker_u1": (270.0, 270.0, 270.0), "bambu_p1s": (256.0, 256.0, 250.0)}
    monkeypatch.setattr(dispatch, "bed_of", lambda m: beds.get(m))
    monkeypatch.setattr(dispatch, "hard_nozzle", lambda m, s, st: m == "snapmaker_u1")
    sliced, jobs, notes = [], [], []

    async def start_slice(conn, user, body, order_id=None):
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, params) VALUES (?,?,?,?,?)",
            (body.file_id, user["id"], body.printer_id, "m", json.dumps({"order": order_id, "mapping": body.mapping})),
        ).lastrowid
        sliced.append((order_id, body))
        return {"id": sid}

    async def new_job(conn, s, user_id, action, options, plate_confirmed, mapping=None):
        if not plate_confirmed and not manager.public(s["printer_id"])["plate_clear"]:
            raise HTTPException(409, {"code": "plate_not_clear"})
        jid = conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status) VALUES (?,?,?,?,?)",
            (s["id"], s["printer_id"], user_id, "x", "sending"),
        ).lastrowid
        jobs.append((jid, s["id"], plate_confirmed, options))
        return {"id": jid}

    async def notify(kind, title, body, url="#/", tag=None, user_id=None, **kw):
        notes.append((kind, title, url))
        return 1

    monkeypatch.setattr(printing, "start_slice", start_slice)
    monkeypatch.setattr(printing, "_new_job", new_job)
    monkeypatch.setattr(push, "notify", notify)
    dispatch.free_since.clear()
    yield {"u1": u1, "p1s": p1s, "sliced": sliced, "jobs": jobs, "notes": notes, "client": client}
    for pid in (u1, p1s):
        manager.adapters.pop(pid, None)
        manager.rows.pop(pid, None)
    dispatch.enabled = True


def _order(client, **kw):
    body = {"file_id": 1, "wants": [{"type": "PLA", "color": RED}], **kw}
    r = client.post("/api/orders", json=body)
    assert r.status_code == 201, r.text
    return r.json()["orders"]


def _get(oid):
    conn = db.connect()
    try:
        return orders.load(conn, oid)
    finally:
        conn.close()


def _finish_slice(sid, status="done", result=None, error=None):
    from app import config

    result = {"output": "x.gcode", **(result or {})}
    (config.SLICES_DIR / str(sid)).mkdir(parents=True, exist_ok=True)
    (config.SLICES_DIR / str(sid) / "x.gcode").write_text(";")
    conn = db.connect()
    try:
        conn.execute(
            "UPDATE slices SET status = ?, result = ?, error = ? WHERE id = ?", (status, json.dumps(result), error, sid)
        )
    finally:
        conn.close()
    asyncio.run(dispatch.on_slice_end(sid))


# --- Creating, listing, changing ---------------------------------------------------------------


def test_create_and_list(farm):
    c = farm["client"]
    o = _order(c, color_mode="exact", allowed=[farm["u1"], 999], wants=[{"type": "pla", "color": "e02020"}])[0]
    assert o["status"] == "waiting" and o["name"] == "Halter" and o["color_mode"] == "exact"
    assert o["wants"] == [{"type": "PLA", "color": RED}] and o["allowed"] == [farm["u1"]]
    assert o["fits"] == [farm["u1"]]
    lst = c.get("/api/orders").json()["orders"]
    assert [x["id"] for x in lst] == [o["id"]]
    assert c.get("/api/orders/summary").json() == {"waiting": 1, "ready": 0}
    assert c.post("/api/orders", json={"file_id": 1, "allowed": [999]}).status_code == 400
    assert c.post("/api/orders", json={"file_id": 77}).status_code == 404


def test_several_plates_one_order_each(farm):
    os_ = _order(farm["client"], file_id=2, plate=1, plates=[2, 3, 3, 9])
    assert [o["plate"] for o in os_] == [1, 2, 3]
    assert [o["name"] for o in os_] == ["Set (1/3)", "Set (2/3)", "Set (3/3)"]
    assert [o["position"] for o in os_] == [1, 2, 3]


def test_copies_one_order_each(farm):
    m = [1, 0, 0, 0, 1, 0, 0, 0, 1, 100, 100, 0]
    os_ = _order(
        farm["client"],
        edit=[{"src": 0, "m": m}],
        extra_edits=[[{"src": 0, "m": m}]] * 2,
        bounds=[90, 90, 110, 110, 10],
        bed=[256, 256],
    )
    assert len(os_) == 3
    specs = [json.loads(_get(o["id"])["spec"]) for o in os_]
    assert specs[0]["bounds"] and specs[1]["bounds"] is None and specs[1]["edit"] == [{"src": 0, "m": m}]


def test_missing_filament_is_named(farm):
    o = _order(farm["client"], wants=[{"type": "PETG", "color": WHITE}])[0]
    assert o["fits"] == [] and o["missing"] == {"type": "PETG", "color": WHITE}


def test_reorder_and_settings(farm):
    c = farm["client"]
    a, b, d = (_order(c)[0]["id"] for _ in range(3))
    r = c.patch(f"/api/orders/{d}", json={"position": 1})
    assert r.status_code == 200, r.text
    order = [x["id"] for x in c.get("/api/orders").json()["orders"]]
    assert order == [d, a, b]
    r = c.patch(f"/api/orders/{a}", json={"color_mode": "any", "allowed": [farm["p1s"]]})
    assert r.json()["color_mode"] == "any" and r.json()["fits"] == [farm["p1s"]]


def test_delete(farm):
    c = farm["client"]
    oid = _order(c)[0]["id"]
    assert c.delete(f"/api/orders/{oid}").status_code == 200
    assert _get(oid)["status"] == "cancelled"
    conn = db.connect()
    conn.execute("UPDATE orders SET status = 'printing' WHERE id = ?", (oid,))
    conn.close()
    assert c.delete(f"/api/orders/{oid}").json()["detail"]["code"] == "order_running"


# --- Choosing a printer --------------------------------------------------------------------------


def _row(oid):
    return _get(oid)


def test_choose_by_colour_then_free_longest(farm):
    c = farm["client"]
    red = _order(c)[0]["id"]
    white = _order(c, wants=[{"type": "PLA", "color": "#F0F0F0"}])[0]["id"]
    assert dispatch.choose(_row(red), set()) == (farm["u1"], [0])
    assert dispatch.choose(_row(white), set()) == (farm["p1s"], [0])
    # colour doesn't matter: both fit, the one free longer goes first
    anyc = _order(c, color_mode="any")[0]["id"]
    dispatch.free_since.update({farm["u1"]: 200.0, farm["p1s"]: 100.0})
    assert dispatch.choose(_row(anyc), set())[0] == farm["p1s"]
    assert dispatch.choose(_row(anyc), {farm["p1s"]})[0] == farm["u1"]


def test_bed_and_nozzle(farm):
    c = farm["client"]
    big = _order(c, color_mode="any", bounds=[0, 0, 262, 100, 20], bed=[270, 270])[0]["id"]
    assert dispatch.check(_row(big), farm["p1s"]) == (None, "bed_small")
    assert dispatch.check(_row(big), farm["u1"])[0]
    tall = _order(c, color_mode="any", bounds=[0, 0, 50, 50, 260], bed=[270, 270])[0]["id"]
    assert dispatch.check(_row(tall), farm["p1s"])[1] == "bed_small"
    manager.adapters[farm["p1s"]].state["tools"].append(_t(1, "PA-CF", "#000000"))
    manager.adapters[farm["u1"]].state["tools"].append(_t(2, "PA-CF", "#000000"))
    cf = _order(c, wants=[{"type": "PA-CF", "color": "#000000"}])[0]["id"]
    assert dispatch.check(_row(cf), farm["p1s"]) == (None, "nozzle_soft")
    assert dispatch.choose(_row(cf), set()) == (farm["u1"], [2])


def test_busy_printers_are_skipped(farm):
    c = farm["client"]
    conn = db.connect()
    try:
        assert dispatch._busy(conn) == set()
        manager.adapters[farm["u1"]].state["status"] = "printing"
        manager.adapters[farm["p1s"]].state["status"] = "offline"
        assert dispatch._busy(conn) == {farm["u1"], farm["p1s"]}
        manager.adapters[farm["u1"]].state["status"] = "finished"
        manager.adapters[farm["p1s"]].state["status"] = "idle"
        conn.execute(
            "INSERT INTO slices(id, file_id, user_id, printer_id, model) VALUES (50, 1, 1, ?, 'm')", (farm["p1s"],)
        )
        conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status) VALUES (50, ?, 1, 'x', 'queued')",
            (farm["p1s"],),
        )
        assert dispatch._busy(conn) == {farm["p1s"]}
    finally:
        conn.close()
    oid = _order(c)[0]["id"]
    conn = db.connect()
    conn.execute("UPDATE orders SET status = 'ready', printer_id = ? WHERE id = ?", (farm["u1"], oid))
    try:
        assert farm["u1"] in dispatch._busy(conn)
    finally:
        conn.close()


# --- Slicing, starting ------------------------------------------------------------------------


def test_run_slices_for_the_chosen_printer(farm):
    c = farm["client"]
    m = [1, 0, 0, 0, 1, 0, 0, 0, 1, 100, 120, 0]
    red = _order(
        c,
        edit=[{"src": 0, "m": m}],
        bounds=[90, 110, 110, 130, 10],
        bed=[256, 256],
        basic={"quality": "fine"},
        options={"timelapse": True, "bogus": 1},
    )[0]["id"]
    nothing = _order(c, wants=[{"type": "TPU", "color": RED}])[0]["id"]
    white = _order(c, wants=[{"type": "PLA", "color": WHITE}])[0]["id"]
    asyncio.run(dispatch.run())
    o = _get(red)
    assert o["status"] == "slicing" and o["printer_id"] == farm["u1"] and o["slice_id"]
    assert _get(nothing)["status"] == "waiting"
    assert _get(white)["printer_id"] == farm["p1s"]
    oid, body = farm["sliced"][0]
    assert oid == red and body.printer_id == farm["u1"] and body.mapping == [0]
    assert body.basic == {"quality": "fine"} and body.plate_type is None and not body.then
    # arrangement centred on the 270 mm bed of the U1
    assert body.edit[0]["m"][9:11] == [135.0, 135.0]
    # both printers reserved now: a further red order waits
    again = _order(c)[0]["id"]
    asyncio.run(dispatch.run())
    assert _get(again)["status"] == "waiting" and len(farm["sliced"]) == 2


def _sliced(farm, **kw):
    oid = _order(farm["client"], **kw)[0]["id"]
    asyncio.run(dispatch.run())
    return oid, _get(oid)["slice_id"]


def test_after_slicing_ask_first(farm):
    oid, sid = _sliced(farm, options={"timelapse": True})
    _finish_slice(sid)
    assert _get(oid)["status"] == "ready" and _get(oid)["reason"] is None
    assert farm["notes"][-1][0] == "queue" and "U1" in farm["notes"][-1][1]
    assert not farm["jobs"]
    c = farm["client"]
    assert c.get("/api/orders/summary").json()["ready"] == 1
    # the plate isn't clear (finished, not confirmed): ask
    manager.adapters[farm["u1"]].state.update(status="finished", job_file="old.gcode")
    r = c.post(f"/api/orders/{oid}/start", json={})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "plate_not_clear"
    r = c.post(f"/api/orders/{oid}/start", json={"plate_confirmed": True})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "sending" and r.json()["job_id"] == farm["jobs"][0][0]
    assert farm["jobs"][0][2] is True and farm["jobs"][0][3] == {"timelapse": True}
    # the order follows its job
    asyncio.run(dispatch.on_job({"id": r.json()["job_id"], "status": "printing"}))
    assert _get(oid)["status"] == "printing"
    asyncio.run(dispatch.on_job({"id": r.json()["job_id"], "status": "failed", "error": {"code": "printer_error"}}))
    assert _get(oid)["status"] == "failed" and _get(oid)["reason"] == "printer_error"


def test_auto_start_only_with_a_clear_plate(farm):
    manager.rows[farm["u1"]]["settings"]["auto_start"] = True
    manager.adapters[farm["u1"]].state.update(status="finished", job_file="old.gcode")
    oid, sid = _sliced(farm)
    _finish_slice(sid)
    assert _get(oid)["status"] == "ready" and not farm["jobs"]
    # "Plate is clear" → the next run starts it without asking
    manager.rows[farm["u1"]]["settings"]["cleared"] = "old.gcode"
    asyncio.run(dispatch.run())
    assert _get(oid)["status"] == "sending" and farm["jobs"][0][2] is False


def test_auto_start_right_after_slicing(farm):
    manager.rows[farm["u1"]]["settings"]["auto_start"] = True
    oid, sid = _sliced(farm)
    _finish_slice(sid)
    assert _get(oid)["status"] == "sending" and len(farm["jobs"]) == 1
    assert not [n for n in farm["notes"] if n[0] == "queue"]


def test_hold_reason_stops_auto_start(farm):
    manager.rows[farm["u1"]]["settings"]["auto_start"] = True
    oid, sid = _sliced(farm)
    _finish_slice(sid, result={"warnings": [{"code": "nozzle_too_soft"}]})
    o = _get(oid)
    assert o["status"] == "ready" and o["reason"] == "nozzle_too_soft" and not farm["jobs"]
    assert farm["notes"][-1][0] == "problem"
    asyncio.run(dispatch.run())
    assert not farm["jobs"]


def test_failed_slice(farm):
    oid, sid = _sliced(farm)
    _finish_slice(sid, status="failed", error=json.dumps({"code": "profile_missing"}))
    o = _get(oid)
    assert o["status"] == "failed" and o["reason"] == "profile_missing"
    # print it again: waits again
    r = farm["client"].post(f"/api/orders/{oid}/release")
    assert r.status_code == 200 and r.json()["status"] == "waiting" and r.json()["skipped"] == []


def test_another_printer(farm):
    oid, sid = _sliced(farm, color_mode="any")
    assert _get(oid)["printer_id"] == farm["u1"] or _get(oid)["printer_id"] == farm["p1s"]
    first = _get(oid)["printer_id"]
    r = farm["client"].post(f"/api/orders/{oid}/release")
    assert r.json()["status"] == "waiting" and r.json()["skipped"] == [first]
    asyncio.run(dispatch.run())
    assert _get(oid)["printer_id"] not in (None, first)
    # a changed choice of printers forgets the skipped one
    farm["client"].post(f"/api/orders/{oid}/release")
    r = farm["client"].patch(f"/api/orders/{oid}", json={"allowed": []})
    assert r.json()["skipped"] == []


def test_lost_printer_or_slice_waits_again(farm):
    oid, sid = _sliced(farm)
    manager.adapters[farm["u1"]].state["status"] = "offline"
    asyncio.run(dispatch.run())
    o = _get(oid)
    assert o["status"] == "waiting" and o["reason"] == "printer_offline"
    # restart while slicing: the slice is marked failed ("restart") → waits again instead of failing
    manager.adapters[farm["u1"]].state["status"] = "idle"
    asyncio.run(dispatch.run())
    sid = _get(oid)["slice_id"]
    conn = db.connect()
    conn.execute(
        "UPDATE slices SET status = 'failed', error = ? WHERE id = ?",
        (json.dumps({"code": "slice_failed", "detail": "restart"}), sid),
    )
    conn.close()
    manager.adapters[farm["u1"]].state["status"] = "printing"  # so it isn't sliced again right away
    asyncio.run(dispatch.run())
    assert _get(oid)["status"] == "waiting"


def test_printer_setting_admin_only(farm, client):
    r = client.patch(f"/api/printers/{farm['u1']}", json={"auto_start": True})
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["auto_start"] is True
    r = client.patch(f"/api/printers/{farm['u1']}", json={"auto_start": False})
    assert "auto_start" not in r.json()["settings"]


# --- Family mode: an approved wish follows its order ------------------------------------------


def test_wish_follows_the_order(farm):
    c = farm["client"]
    conn = db.connect()
    try:
        wid = conn.execute("INSERT INTO wishes(user_id, file_id, name) VALUES (1, 1, 'Halter.stl')").lastrowid
    finally:
        conn.close()
    oid = _order(c, wish_id=wid)[0]["id"]
    w = c.get(f"/api/wishes/{wid}").json()
    assert w["status"] == "queued" and w["order_id"] == oid
    asyncio.run(dispatch.run())
    _finish_slice(_get(oid)["slice_id"])
    jid = c.post(f"/api/orders/{oid}/start", json={}).json()["job_id"]
    asyncio.run(dispatch.on_job({"id": jid, "status": "printing"}))
    assert c.get(f"/api/wishes/{wid}").json()["status"] == "printing"
    asyncio.run(dispatch.on_job({"id": jid, "status": "done"}))
    assert c.get(f"/api/wishes/{wid}").json()["status"] == "done"


def test_cleanup_keeps_the_slice_of_a_ready_order(farm):
    from app import config

    oid, sid = _sliced(farm)
    _finish_slice(sid)
    conn = db.connect()
    try:
        conn.execute("UPDATE slices SET created_at = datetime('now', '-3 days') WHERE id = ?", (sid,))
        printing.cleanup_slices(conn)
        assert (config.SLICES_DIR / str(sid) / "x.gcode").exists()
        conn.execute("UPDATE orders SET status = 'done' WHERE id = ?", (oid,))
        printing.cleanup_slices(conn)
        assert not (config.SLICES_DIR / str(sid)).exists()
    finally:
        conn.close()
