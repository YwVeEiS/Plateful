"""Learning path (B5): ticks from jobs, calibrations and ratings; hide/skip per account; slots per material."""
import json

from app import db, learn
from app.printers.manager import manager

BASIC = {"quality": "standard", "supports": "off", "adhesion": "auto", "strength": "normal"}


def _printer(conn, name="U1"):
    return conn.execute("INSERT INTO printers(name, model, protocol, host) VALUES (?, 'snapmaker_u1', 'moonraker', 'x')",
                        (name,)).lastrowid


def _print(conn, pid, file_name, status="done", kind="model", user_id=1, **params):
    fid = conn.execute("INSERT INTO files(user_id, name, ext, size, sha256, kind) VALUES (?, ?, '.3mf', 1, 'x', ?)",
                       (user_id, file_name, kind)).lastrowid
    p = {"mapping": [0], "basic": dict(BASIC), **params}
    sid = conn.execute("INSERT INTO slices(file_id, user_id, printer_id, model, status, params) "
                       "VALUES (?, ?, ?, 'snapmaker_u1', 'done', ?)", (fid, user_id, pid, json.dumps(p))).lastrowid
    return conn.execute("INSERT INTO jobs(slice_id, printer_id, user_id, name, status) VALUES (?, ?, ?, 'x', ?)",
                        (sid, pid, user_id, status)).lastrowid


def _calib(conn, pid, kind, status="applied", tool=0, material="PLA", new=None, user_id=1):
    params = {"applied": {"new": new or {}}} if status == "applied" else {}
    conn.execute("INSERT INTO calibrations(user_id, printer_id, tool, kind, material, status, params) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)", (user_id, pid, tool, kind, material, status, json.dumps(params)))


def _steps(data):
    return {s["id"]: s for s in data["steps"]}


def test_steps_order_and_calib_entries():
    assert learn.STEPS[:2] == ("printer", "test_print")
    assert [s for s in learn.STEPS if s.startswith("calib_")] == [f"calib_{k}" for k, _ in learn.CALIB_STEPS]
    assert learn.STEPS[-1] == "rated_good"
    assert set(learn.GROUPS) == set(learn.STEPS)
    assert all(s in learn.ACTIONS for s in learn.STEPS if not s.startswith("calib_"))


def test_clean_state():
    assert learn.clean_state(None) == {"hidden": False, "skipped": []}
    assert learn.clean_state({"hidden": 1, "skipped": ["brim", "brim", "nope", 3]}) == \
        {"hidden": False, "skipped": ["brim"]}
    assert learn.clean_state({"hidden": True, "skipped": "brim"}) == {"hidden": True, "skipped": []}


def test_empty_account(client, admin):
    d = client.get("/api/learn").json()
    assert d["hidden"] is False and d["done"] == 0 and d["total"] == len(learn.STEPS)
    assert d["next"] == "printer"
    s = _steps(d)
    assert s["printer"]["action"] == "/setup"
    assert s["calib_flow"]["action"] == "/more/calibrate" and s["calib_flow"]["kind"] == "flow"
    assert s["test_print"]["group"] == "start" and s["calib_pa"]["group"] == "calibrate"
    assert d["slots"] == []


def test_ticks_from_data(client, admin):
    conn = db.connect()
    try:
        pid = _printer(conn)
        _print(conn, pid, "OrcaCube_v2.3mf")                                     # test print
        _print(conn, pid, "Clip.stl", basic={**BASIC, "supports": "auto"})       # own model with supports
        _print(conn, pid, "Halter.3mf", status="failed", basic={**BASIC, "adhesion": "on"})  # failed: no brim tick
        _print(conn, pid, "Kalibrierung Flow PLA.3mf", kind="calibration", mapping=[0, 1])  # calibration: ignored
        _print(conn, pid, "Stanford_Bunny.3mf", mapping=[0, 2])                  # other sample: multi-colour only
        _calib(conn, pid, "flow", new={"filament_flow_ratio": 0.96})
        _calib(conn, pid, "retract", new={"filament_retraction_length": 0.6})
        _calib(conn, pid, "pa", status="printed")                                # not applied yet
        _calib(conn, pid, "temp", status="discarded")
        jid = _print(conn, pid, "Box.stl")
        conn.execute("INSERT INTO print_feedback(job_id, user_id, rating) VALUES (?, 1, 'good')", (jid,))
        conn.commit()
    finally:
        conn.close()
    manager.rows[pid] = {"id": pid, "name": "U1", "model": "snapmaker_u1", "protocol": "moonraker", "host": "x",
                         "settings": {}}
    try:
        d = client.get("/api/learn").json()
    finally:
        manager.rows.pop(pid, None)
    s = _steps(d)
    done = {k for k, v in s.items() if v["done"]}
    assert done == {"printer", "test_print", "own_model", "supports", "multicolor", "calib_flow", "calib_retract",
                    "rated_good"}
    assert d["done"] == len(done)
    assert d["next"] == "calib_temp"
    assert s["calib_flow"]["result"]["values"] == {"filament_flow_ratio": 0.96}
    assert s["calib_flow"]["result"]["printer"] == "U1" and s["calib_flow"]["result"]["material"] == "PLA"
    assert s["calib_pa"]["result"] is None


def test_other_accounts_prints_dont_count(client, admin):
    conn = db.connect()
    try:
        pid = _printer(conn)
        conn.execute("INSERT INTO users(username, password_hash) VALUES ('bea', 'x')")
        _print(conn, pid, "OrcaCube_v2.3mf", user_id=2)
        _calib(conn, pid, "flow", user_id=2)
        conn.commit()
    finally:
        conn.close()
    s = _steps(client.get("/api/learn").json())
    assert not s["test_print"]["done"] and not s["calib_flow"]["done"]


def test_hide_and_skip(client, admin):
    d = client.put("/api/learn", json={"skip": "multicolor"}).json()
    assert d["skipped"] == ["multicolor"] and _steps(d)["multicolor"]["skipped"]
    d = client.put("/api/learn", json={"skip": "printer"}).json()
    assert d["next"] == "test_print"
    d = client.put("/api/learn", json={"hidden": True}).json()
    assert d["hidden"] is True and d["skipped"] == ["multicolor", "printer"]
    # kept across requests and next to the other account settings
    client.put("/api/me/settings", json={"settings": {"theme": "dark"}})
    d = client.get("/api/learn").json()
    assert d["hidden"] is True and d["skipped"] == ["multicolor", "printer"]
    d = client.put("/api/learn", json={"hidden": False, "unskip": "printer"}).json()
    assert d["hidden"] is False and d["skipped"] == ["multicolor"]
    assert client.put("/api/learn", json={"skip": "nope"}).status_code == 400


def test_per_account(client, admin):
    client.put("/api/learn", json={"hidden": True})
    client.post("/api/auth/logout")
    conn = db.connect()
    try:
        from app.auth import hash_password
        conn.execute("INSERT INTO users(username, password_hash) VALUES ('bea', ?)", (hash_password("geheim123"),))
        conn.commit()
    finally:
        conn.close()
    assert client.post("/api/auth/login", json={"username": "bea", "password": "geheim123"}).status_code == 200
    d = client.get("/api/learn").json()
    assert d["hidden"] is False
    assert _steps(d)["printer"]["action"] is None   # only admins add printers


class _Fake:
    def __init__(self, tools):
        self.state = {"status": "idle", "tools": tools}


def test_slots(client, admin):
    conn = db.connect()
    try:
        pid = _printer(conn)
        _calib(conn, pid, "pa", tool=0, material="pla")
        _calib(conn, pid, "flow", tool=0, material="PLA", user_id=None)   # any account: the slot's profile counts
        _calib(conn, pid, "temp", tool=1, material="PLA")                # slot 2 holds PETG now
        conn.commit()
    finally:
        conn.close()
    manager.rows[pid] = {"id": pid, "name": "U1", "model": "snapmaker_u1", "protocol": "moonraker", "host": "x",
                         "settings": {}}
    manager.adapters[pid] = _Fake([
        {"index": 0, "label": "1", "type": "PLA", "color": "#FF0000"},
        {"index": 1, "label": "2", "type": "PETG", "color": "#00FF00"},
        {"index": 2, "label": "3", "type": None, "empty": True},
    ])
    try:
        d = client.get("/api/learn").json()
    finally:
        manager.adapters.pop(pid, None)
        manager.rows.pop(pid, None)
    assert [(x["tool"], x["material"], x["done"]) for x in d["slots"]] == [(0, "PLA", ["flow", "pa"]),
                                                                         (1, "PETG", [])]
    assert d["slots"][1]["label"] == "2" and d["slots"][1]["printer"] == "U1"


def test_requester_forbidden():
    from app.main import requester_allowed
    assert not requester_allowed("GET", "/api/learn")
