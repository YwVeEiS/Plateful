"""More colours than slots (engine/swaps.py, swapwatch.py): layers per filament from the G-code, the swap plan, the
pauses in the job's copy, the state of a swap during the print and the API."""

import asyncio
import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from app import config, db, printing, push, swapwatch
from app.engine import scene, slicer, swaps
from app.printers.base import Adapter, empty_state
from app.printers.manager import manager
from app.printing.slices import filament_colors

from .fakes import ProtocolCaps
from .test_adaptive import APP_ORCA, stl
from .test_machines import APP_PROFILES, lib  # noqa: F401

RED, GREEN, BLUE, YELLOW, PINK = "#FF0000", "#00FF00", "#0000FF", "#FFFF00", "#FF00FF"


def orca_gcode(layers: list[list[int]], bambu: bool = False) -> bytes:
    """G-code with one extrusion per filament and layer, a tool change (U1 block or Bambu M620) before each new one."""
    out = ["; HEADER", "T0", "G1 X1 E5 ; start purge (before the first layer: not counted)"]
    tool = 0
    for i, fils in enumerate(layers, 1):
        out.append("; CHANGE_LAYER" if bambu else ";LAYER_CHANGE")
        out.append(f";Z:{i * 0.2:.1f}")
        for f in fils:
            if f != tool:
                if bambu:
                    out += [f"M620 S{f}A", f"T{f}", f"M621 S{f}A"]
                else:
                    out += ["; filament end gcode", f"; Change Tool{tool} -> Tool{f} (layer {i - 1})", f"T{f}"]
                tool = f
            out.append(f"G1 X10 Y10 E0.5 ; filament {f}")
            out.append("G1 E-0.8 ; retract")
    out += ["; end", "T1000" if bambu else "M104 S0", "G1 E-2"]
    return ("\n".join(out) + "\n").encode()


# feet in pink (layers 1–3), body red/green/blue/yellow, eyes in pink again would overlap; here: eyes in white
FIVE = [[4], [4], [4, 0], [0, 1], [1, 2], [2, 3], [3, 1]]


def result_for(data: bytes, colors=(RED, GREEN, BLUE, YELLOW, PINK), types=None) -> dict:
    return {
        **swaps.scan(data),
        "filament_colours": list(colors),
        "filament_types": list(types or ["PLA"] * len(colors)),
    }


def tools(colors=(PINK, GREEN, BLUE, YELLOW), kind="PLA") -> list[dict]:
    return [{"index": i, "label": str(i + 1), "type": kind, "color": c, "empty": False} for i, c in enumerate(colors)]


# --- scan -------------------------------------------------------------------------------------------


def test_scan_counts_layers_per_filament_after_the_start_gcode():
    r = swaps.scan(orca_gcode(FIVE))
    assert r["spans"] == {"0": [3, 4], "1": [4, 7], "2": [5, 6], "3": [6, 7], "4": [1, 3]}
    # the first tool change after the last use: pink leaves for red on layer 3
    assert r["releases"]["4"] == [3, 0]
    assert r["releases"]["3"] == [7, 1]  # yellow, then green on the last layer
    on, off, on_layer = r["order"]["0"]
    assert on < off and on_layer == 3


def test_scan_reads_bambu_markers_and_ignores_t1000():
    r = swaps.scan(orca_gcode(FIVE, bambu=True))
    assert r["spans"]["4"] == [1, 3] and r["spans"]["3"] == [6, 7]
    assert "1000" not in r["spans"]


def test_scan_absolute_extrusion():
    data = b"M82\nT0\n;LAYER_CHANGE\nG1 X1 E1\nG1 X2 E2\nT1\nG92 E0\n;LAYER_CHANGE\nG1 X1 E0.5\nG1 X2 E0.4\n"
    r = swaps.scan(data)
    assert r["spans"] == {"0": [1, 1], "1": [2, 2]}


# --- plan -------------------------------------------------------------------------------------------


def test_plan_five_colours_four_slots_one_swap():
    res = result_for(orca_gcode(FIVE))
    p = swaps.plan(res, [0, 1, 2, 3, 0], tools(), live=True)
    assert p["conflicts"] == [] and p["colors"] == 5 and p["slots"] == 4
    (s,) = p["swaps"]
    assert s["tool"] == 0 and s["from"] == [4] and s["to"] == [0]
    assert s["from_color"] == PINK and s["to_color"] == RED and s["type"] == "PLA"
    assert s["after"] == 3 and s["pause"] == 3
    # pink is followed directly by red on the same slot: the old filament is still in the toolhead
    assert s["free"] is None and s["live"] is False
    assert p["start"] == [{"tool": 0, "filament": 4, "color": PINK, "ok": True}]


def test_plan_live_when_another_slot_comes_in_between():
    # pink, then green and blue on other slots, then yellow comes into pink's slot
    layers = [[4], [4, 1], [1], [1, 2], [2, 3], [3]]
    res = result_for(orca_gcode(layers))
    p = swaps.plan(res, [-1, 1, 2, 0, 0], tools(), live=True)
    (s,) = p["swaps"]
    assert s["from"] == [4] and s["to"] == [3] and s["free"] == 2 and s["live"] is True
    assert swaps.plan(res, [-1, 1, 2, 0, 0], tools(), live=False)["swaps"][0]["live"] is False


def test_plan_names_overlapping_colours():
    res = result_for(orca_gcode(FIVE))
    assert swaps.plan(res, [0, 1, 2, 3, 1], tools())["conflicts"] == []  # pink (1–3), then green (4–7)
    # red ends on layer 4 before green starts there: one after the other within a layer is fine
    assert swaps.plan(res, [0, 0, 2, 3, 4], tools())["conflicts"] == []
    p = swaps.plan(res, [0, 2, 2, 3, 4], tools())  # green comes back on layer 7, after blue
    (c,) = p["conflicts"]
    assert c["kind"] == "overlap" and c["tool"] == 2 and {c["a"], c["b"]} == {1, 2}
    assert (c["from"], c["to"]) == (5, 6)
    assert p["swaps"] == []


def test_plan_same_colour_on_one_slot_is_no_swap():
    res = result_for(orca_gcode(FIVE), colors=(RED, GREEN, BLUE, YELLOW, "#FE0101"))
    p = swaps.plan(res, [0, 1, 2, 3, 0], tools((RED, GREEN, BLUE, YELLOW)))
    assert p["swaps"] == [] and p["conflicts"] == [] and p["colors"] == 4


def test_plan_only_the_same_material():
    res = result_for(orca_gcode(FIVE), types=["PLA", "PLA", "PLA", "PLA", "PETG"])
    (c,) = swaps.plan(res, [0, 1, 2, 3, 0], tools())["conflicts"]
    assert c["kind"] == "material"


def test_plan_start_says_when_the_slot_needs_another_spool_first():
    res = result_for(orca_gcode(FIVE))
    p = swaps.plan(res, [0, 1, 2, 3, 0], tools((RED, GREEN, BLUE, YELLOW)))
    assert p["start"][0]["ok"] is False and p["start"][0]["color"] == PINK


def test_plan_without_layer_data():
    p = swaps.plan({"filament_colours": [RED, GREEN]}, [0, 0], tools())
    assert p["known"] is False and p["swaps"] == []


def test_suggest_moves_the_extra_colour_where_it_fits():
    loaded = tools((RED, GREEN, BLUE, YELLOW))
    # the eyes (pink, 5–6) have no spool; on green's slot they overlap green, which comes back on layer 6
    layers = [[0, 1], [1, 0], [1, 2], [2, 3], [3, 4], [4, 1]]
    res = result_for(orca_gcode(layers))
    bad = [0, 1, 2, 3, 1]
    assert swaps.plan(res, bad, loaded)["conflicts"]
    m = swaps.suggest(res, bad, loaded)
    assert m == [0, 1, 2, 3, 0]  # after red (done on layer 2): the most time to swap
    assert swaps.plan(res, m, loaded)["conflicts"] == []
    assert swaps.suggest(res, m, loaded) is None  # nothing to fix


# --- pauses in the job's copy ----------------------------------------------------------------------------


def test_insert_pause_before_the_u1_tool_change_block():
    data = orca_gcode(FIVE)
    res = result_for(data)
    p = swaps.plan(res, [0, 1, 2, 3, 0], tools())
    out = swaps.insert_pauses(data, p["swaps"], swaps.pause_command("print.gcode")).decode()
    i = out.index("; PLATEFUL_SWAP 1")
    assert out[i:].split("\n")[1] == "PAUSE"
    assert out[i:].split("\n")[2].startswith("; Change Tool4 -> Tool0")
    # the old colour is finished before the pause, the new one starts after it
    assert out.rindex("filament 4") < i < out.index("filament 0")
    assert out.count("PAUSE") == 1


def test_insert_pause_before_bambu_m620():
    data = orca_gcode(FIVE, bambu=True)
    p = swaps.plan(result_for(data), [0, 1, 2, 3, 0], tools())
    out = swaps.insert_pauses(data, p["swaps"], swaps.pause_command("x.gcode.3mf")).decode()
    i = out.index("; PLATEFUL_SWAP 1")
    assert out[i:].split("\n")[1:3] == ["M400 U1", "M620 S0A"]


def test_insert_pause_positions_must_exist():
    with pytest.raises(ValueError):
        swaps.insert_pauses(b";LAYER_CHANGE\nG1 E1\n", [{"n": 1, "tool": 0, "on": 99}], "PAUSE")


def test_job_copy_of_a_bambu_file_updates_the_md5(tmp_path: Path):
    data = orca_gcode(FIVE, bambu=True)
    src = tmp_path / "print.gcode.3mf"
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("Metadata/plate_1.gcode", data)
        z.writestr("Metadata/plate_1.gcode.md5", hashlib.md5(data).hexdigest().upper())
        z.writestr("Metadata/plate_1.png", b"png")
    p = swaps.plan(result_for(data), [0, 1, 2, 3, 0], tools())
    dst = tmp_path / "job.gcode.3mf"
    swaps.write_job_copy(src, dst, p["swaps"])
    with zipfile.ZipFile(dst) as z:
        g = z.read("Metadata/plate_1.gcode")
        assert b"M400 U1" in g
        assert z.read("Metadata/plate_1.gcode.md5").decode() == hashlib.md5(g).hexdigest().upper()
        assert z.read("Metadata/plate_1.png") == b"png"


def test_color_name():
    assert swaps.color_name("#fefefe") == "Weiß (#FEFEFE)"
    assert swaps.color_name(None) == "die neue Farbe"


# --- colours written for slicing --------------------------------------------------------------------------


def test_filament_colors_keep_their_own_colour_when_swapped_in():
    t = tools()
    wanted = [{"color": c} for c in (RED, GREEN, BLUE, YELLOW, "#EE00EE")]
    assert filament_colors(t, [0, 1, 2, 3, 0], wanted) == [PINK, GREEN, BLUE, YELLOW, PINK]  # as before
    assert filament_colors(t, [0, 1, 2, 3, 0], wanted, swap=True) == [RED, GREEN, BLUE, YELLOW, PINK]


# --- during the print (swapwatch.step) ---------------------------------------------------------------------


def swap(**kw) -> dict:
    return {"n": 1, "tool": 0, "after": 10, "pause": 20, "free": 12, "live": True, "state": "pending", **kw}


def st(status="printing", layer=5, **kw) -> dict:
    return {"status": status, "layer": layer, "layers": 100, "remaining": 9000, "active_tool": 1, **kw}


def test_live_swap_is_due_once_the_slot_is_free():
    s = swap()
    assert swapwatch.step(1, s, st(), st(layer=11), True) is None
    assert swapwatch.step(1, s, st(), st(layer=12, active_tool=0), True) is None  # still in the toolhead
    assert swapwatch.step(1, s, st(), st(layer=12, active_tool=1), True) == "swap_now"
    assert s["state"] == "due"


def test_pause_swap_heads_up_before_the_pause():
    s = swap(live=False, free=None)
    assert swapwatch.step(1, s, st(), st(layer=5, remaining=9500), True) is None  # pause in ~25 min
    assert swapwatch.step(1, s, st(), st(layer=11), True) == "heads_up"  # old colour done


def test_confirmed_swap_resumes_at_its_pause(monkeypatch):
    monkeypatch.setattr(push, "manual_pause", {})
    s = swap(state="confirmed")
    assert swapwatch.step(1, s, st(), st("paused", layer=20), True) == "resume"
    assert s["state"] == "resuming"
    assert swapwatch.step(1, s, st(), st("paused", layer=20), True) is None  # waits for the printer
    assert swapwatch.step(1, s, st("paused", layer=20), st("printing", layer=20), True) == "done"


def test_unconfirmed_swap_waits_in_the_pause_and_is_done_after_it(monkeypatch):
    monkeypatch.setattr(push, "manual_pause", {})
    s = swap(state="due")
    assert swapwatch.step(1, s, st(), st("paused", layer=19), True) == "waiting"
    assert swapwatch.step(1, s, st("paused", layer=19), st("paused", layer=19), True) is None
    assert swapwatch.step(1, s, st("paused", layer=19), st("printing", layer=20), True) == "done"


def test_other_pauses_are_left_alone(monkeypatch):
    monkeypatch.setattr(push, "manual_pause", {1: 1e12})  # someone paused in Plateful just now
    s = swap(state="confirmed")
    assert swapwatch.step(1, s, st(), st("paused", layer=20), True) is None
    monkeypatch.setattr(push, "manual_pause", {})
    assert swapwatch.step(1, s, st(), st("paused", layer=20, error="runout"), True) is None
    assert swapwatch.step(1, s, st(), st("paused", layer=8), True) is None  # another layer
    for stage in ("paused_user", "paused_ams", "paused_clog"):  # the user's pause, the AMS, a clog …
        assert swapwatch.step(1, s, st(), st("paused", layer=20, stage=stage), True) is None
    assert swapwatch.step(1, s, st(), st("paused", layer=20), False) is None  # not the next open swap
    assert s["state"] == "confirmed"
    # resumed from a pause before the swap's layer: not done
    assert swapwatch.step(1, s, st("paused", layer=8), st("printing", layer=8), True) is None


def test_only_the_next_open_swap_matches_a_pause(monkeypatch):
    monkeypatch.setattr(push, "manual_pause", {})
    one, two = swap(n=1, pause=20, state="due"), swap(n=2, pause=21, state="confirmed")
    planned = [one, two]
    assert swapwatch.next_open(planned) is one
    paused = st("paused", layer=20)
    # the pause on layer 20 belongs to swap 1 (unconfirmed): swap 2's confirmation must not resume it
    assert swapwatch.step(1, two, st(), paused, swapwatch.next_open(planned) is two) is None
    assert swapwatch.step(1, one, st(), paused, swapwatch.next_open(planned) is one) == "waiting"
    assert two["state"] == "confirmed"
    # swap 1 goes on: swap 2 is not done by that
    assert swapwatch.step(1, two, paused, st(layer=20), False) is None
    assert swapwatch.step(1, one, paused, st(layer=20), True) == "done"
    assert two["state"] == "confirmed"


def test_pause_expected_uses_the_same_rules(monkeypatch):
    monkeypatch.setattr(push, "manual_pause", {})
    monkeypatch.setattr(swapwatch, "_current", {3: swap(pause=20)})
    assert swapwatch.pause_expected(3, st("paused", layer=20))
    assert not swapwatch.pause_expected(3, st("paused", layer=20, stage="paused_ams"))  # a runout: notify
    assert not swapwatch.pause_expected(3, st("paused", layer=20, error="x"))
    assert not swapwatch.pause_expected(4, st("paused", layer=20))


# --- API ---------------------------------------------------------------------------------------------------


class FakePrinter(ProtocolCaps, Adapter):
    def __init__(self, row, protocol):
        super().__init__(row, self._noop)
        self.protocol = protocol
        self.state = {**empty_state(), "status": "idle", "tools": tools()}
        self.commands: list[str] = []
        self.filament: list[tuple] = []

    async def _noop(self, pid):
        return None

    def check_ready(self, mapping, autoload=False):
        return None

    async def command(self, action):
        self.commands.append(action)

    async def set_filament(self, index, entry, info):
        self.filament.append((index, entry["type"], entry["color"]))


@pytest.fixture()
def bambu(client, admin, monkeypatch):
    sent = []

    async def fake_send(job_id, start):
        sent.append(job_id)

    notes = []

    async def fake_notify(kind, title, body, url="#/", tag=None, user_id=None, image=None, actions=None, keep=False):
        notes.append((kind, title, body, actions))
        return 1

    monkeypatch.setattr(printing.jobs, "_send", fake_send)
    monkeypatch.setattr(push, "notify", fake_notify)
    monkeypatch.setattr(push, "manual_pause", {})
    layers = [[4], [4, 1], [1, 4], [1, 2], [2, 3], [3, 0], [0]]  # pink 1–3 and green 2–4 overlap
    data = orca_gcode(layers, bambu=True)
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('P', 'bambu_p1s', 'bambu', 'x')"
        ).lastrowid
        fid = conn.execute(
            "INSERT INTO files(user_id, name, ext, size, sha256) VALUES (1, 'frog.3mf', '.3mf', 1, 'x')"
        ).lastrowid
        res = {**result_for(data), "output": "print.gcode.3mf", "used_filaments": [0, 1, 2, 3, 4]}
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, status, result, params) "
            "VALUES (?, 1, ?, 'bambu_p1s', 'done', ?, ?)",
            (fid, pid, json.dumps(res), json.dumps({"mapping": [1, 1, 2, 3, 0], "swap": True})),
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    row = {"id": pid, "name": "P", "model": "bambu_p1s", "protocol": "bambu", "host": "x", "settings": {}}
    manager.rows[pid] = row
    a = FakePrinter(row, "bambu")
    manager.adapters[pid] = a
    yield {"pid": pid, "sid": sid, "a": a, "sent": sent, "notes": notes, "data": data}
    manager.adapters.clear()
    manager.rows.clear()


def _set_mapping(sid: int, mapping: list[int], swap: bool = True) -> None:
    conn = db.connect()
    try:
        conn.execute("UPDATE slices SET params = ? WHERE id = ?", (json.dumps({"mapping": mapping, "swap": swap}), sid))
        conn.commit()
    finally:
        conn.close()


def test_slice_swaps_endpoint_with_conflict_and_suggestion(client, bambu):
    _set_mapping(bambu["sid"], [0, 1, 2, 3, 1])  # pink onto green's slot: they overlap
    r = client.get(f"/api/slices/{bambu['sid']}/swaps").json()
    (c,) = r["plan"]["conflicts"]
    assert c["tool"] == 1 and {c["a"], c["b"]} == {1, 4}
    # pink back to its own spool (slot 0); red follows it there
    assert r["suggestion"] == [0, 1, 2, 3, 0]


def test_print_with_overlapping_colours_is_refused(client, bambu):
    _set_mapping(bambu["sid"], [0, 1, 2, 3, 1])
    r = client.post("/api/jobs", json={"slice_id": bambu["sid"], "action": "print", "plate_confirmed": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "swap_conflict"
    assert bambu["sent"] == []


def test_print_with_a_swap_plans_it_and_confirm_resumes(client, bambu):
    pid, a = bambu["pid"], bambu["a"]
    r = client.post("/api/jobs", json={"slice_id": bambu["sid"], "action": "print", "plate_confirmed": True})
    assert r.status_code == 200, r.text
    job = r.json()
    (s,) = job["options"]["swaps"]
    assert s["tool"] == 1 and s["from"] == [1] and s["to"] == [0] and s["state"] == "pending" and s["live"]
    conn = db.connect()
    try:
        conn.execute("UPDATE jobs SET status = 'printing' WHERE id = ?", (job["id"],))
        conn.commit()
    finally:
        conn.close()

    def progress(prev, cur):
        a.state = {**a.state, **cur}
        asyncio.run(swapwatch.on_progress(pid, prev, a.state))

    # not due yet: green is still needed
    assert client.post(f"/api/jobs/{job['id']}/swaps/1/done").status_code == 409
    progress({}, {"status": "printing", "layer": s["free"] + 1, "layers": 7, "remaining": 600, "active_tool": 2})
    kind, title, body, actions = bambu["notes"][-1]
    assert kind == "swap" and "Slot 2" in body and actions[0]["post"].endswith("/swaps/1/done")
    r = client.post(f"/api/jobs/{job['id']}/swaps/1/done")
    assert r.status_code == 200 and r.json()["swap"]["state"] == "confirmed"
    assert a.filament == [(1, "PLA", RED)]  # the AMS slot shows the new spool
    # the printer reaches the pause: Plateful goes on right away, without a "paused" notification
    paused = {"status": "paused", "layer": s["pause"], "active_tool": 2}
    assert swapwatch.pause_expected(pid, paused)
    progress({"status": "printing"}, paused)
    asyncio.run(asyncio.sleep(0))
    assert a.commands == ["resume"]
    j = client.get("/api/jobs").json()["jobs"][0]
    assert j["options"]["swaps"][0]["state"] == "resuming"
    progress(paused, {"status": "printing", "layer": s["pause"]})
    j = client.get("/api/jobs").json()["jobs"][0]
    assert j["options"]["swaps"][0]["state"] == "done"


def test_resume_that_did_not_take_waits_again(client, bambu, monkeypatch):
    monkeypatch.setattr(swapwatch, "RESUME_WAIT", 0)
    pid, a = bambu["pid"], bambu["a"]
    job = client.post("/api/jobs", json={"slice_id": bambu["sid"], "action": "print", "plate_confirmed": True}).json()
    conn = db.connect()
    try:
        opts = job["options"]
        opts["swaps"][0]["state"] = "resuming"
        conn.execute("UPDATE jobs SET status = 'printing', options = ? WHERE id = ?", (json.dumps(opts), job["id"]))
        conn.commit()
    finally:
        conn.close()
    a.state = {**a.state, "status": "paused", "layer": opts["swaps"][0]["pause"]}
    asyncio.run(swapwatch._resume(pid, job["id"], 1))
    assert a.commands == ["resume"]
    assert client.get("/api/jobs").json()["jobs"][0]["options"]["swaps"][0]["state"] == "waiting"
    assert bambu["notes"][-1][1].endswith("Pausiert: Spule tauschen")


def test_without_swap_the_slice_prints_as_before(client, bambu):
    """The queue and API clients slice without "swap": several colours on one slot come from the loaded spool."""
    _set_mapping(bambu["sid"], [0, 1, 2, 3, 1], swap=False)
    r = client.post("/api/jobs", json={"slice_id": bambu["sid"], "action": "print", "plate_confirmed": True})
    assert r.status_code == 200 and "swaps" not in r.json()["options"]
    assert client.get(f"/api/slices/{bambu['sid']}/swaps").json() == {"plan": None, "suggestion": None}


def test_wrong_spool_at_the_start_is_refused(client, bambu):
    bambu["a"].state = {**bambu["a"].state, "tools": tools((PINK, RED, BLUE, YELLOW))}  # slot 2 holds red already
    r = client.post("/api/jobs", json={"slice_id": bambu["sid"], "action": "print", "plate_confirmed": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "swap_start"
    assert r.json()["detail"]["slots"][0]["tool"] == 1
    # only uploading is fine: checked again at the start
    r = client.post("/api/jobs", json={"slice_id": bambu["sid"], "action": "upload"})
    assert r.status_code == 200
    conn = db.connect()
    try:
        conn.execute("UPDATE jobs SET status = 'uploaded' WHERE id = ?", (r.json()["id"],))
        conn.commit()
    finally:
        conn.close()
    r = client.post(f"/api/jobs/{r.json()['id']}/start", json={"plate_confirmed": True})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "swap_start"


def test_job_copy_is_sent_with_the_pause(client, bambu, monkeypatch):
    sent = {}

    async def send_job(path, remote_name, mapping, start, options):
        with zipfile.ZipFile(path) as z:
            sent["gcode"] = z.read("Metadata/plate_1.gcode")
        sent["path"] = path
        return remote_name

    monkeypatch.setattr(bambu["a"], "send_job", send_job, raising=False)
    d = config.SLICES_DIR / str(bambu["sid"])
    d.mkdir(parents=True)
    with zipfile.ZipFile(d / "print.gcode.3mf", "w") as z:
        z.writestr("Metadata/plate_1.gcode", bambu["data"])
    conn = db.connect()
    try:
        jid = conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, mapping, options, position) "
            "VALUES (?, ?, 1, 'frog', 'sending', '[1, 1, 2, 3, 0]', ?, 1)",
            (
                bambu["sid"],
                bambu["pid"],
                json.dumps({"swaps": swaps.plan(result_for(bambu["data"]), [1, 1, 2, 3, 0], tools())["swaps"]}),
            ),
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    asyncio.run(_real_send(jid))
    assert b"; PLATEFUL_SWAP 1" in sent["gcode"] and b"M400 U1" in sent["gcode"]
    assert not sent["path"].exists()  # the copy is gone after sending


async def _real_send(jid: int) -> None:
    await _SEND(jid, True)


_SEND = printing.jobs._send


@pytest.mark.skipif(not APP_ORCA.exists() or not APP_PROFILES.is_dir(), reason="Orca missing")
def test_orca_u1_five_filaments_one_swap(tmp_path, monkeypatch, lib):  # noqa: F811
    """Orca slices five filaments for the four tools of the U1 (T4 in the G-code); the plan finds the swap."""
    monkeypatch.setattr(config, "ORCA_BIN", str(APP_ORCA))
    v = [(0, 0, 0), (20, 0, 0), (20, 20, 0), (0, 20, 0), (0, 0, 20), (20, 0, 20), (20, 20, 20), (0, 20, 20)]
    f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4)]
    f += [(1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    src = tmp_path / "b.stl"
    src.write_bytes(stl([float(c) for t in f for i in t for c in v[i]]))
    ranges = [
        {"min_z": i * 4, "max_z": (i + 1) * 4, "settings": {"extruder": str(e)}} for i, e in enumerate([5, 1, 2, 3, 4])
    ]
    job = slicer.SliceJob(
        src,
        "b.stl",
        "snapmaker_u1",
        tmp_path,
        edit=[{"src": 0, "m": [1, 0, 0, 0, 1, 0, 0, 0, 1, 100, 100, 0]}],
        parts=scene.clean_parts({"0": {"ranges": ranges}}, 1),
        filaments=["Snapmaker PLA Basic @U1"] * 5,
        colors=[RED, GREEN, BLUE, YELLOW, PINK],
    )
    res = asyncio.run(slicer.run(job))
    assert res["spans"]["4"][0] == 1 and res["spans"]["3"][1] >= 95
    p = swaps.plan(res, [0, 1, 2, 3, 0], tools(), live=False)
    assert p["conflicts"] == [] and len(p["swaps"]) == 1 and p["swaps"][0]["to"] == [0]
    out = swaps.insert_pauses((tmp_path / "print.gcode").read_bytes(), p["swaps"], "PAUSE")
    assert out.count(b"\nPAUSE\n") == 1


def test_planned_pause_gets_no_paused_notification(monkeypatch):
    notes = []

    async def fake_notify(kind, *a, **kw):
        notes.append(kind)
        return 1

    monkeypatch.setattr(push, "notify", fake_notify)
    monkeypatch.setattr(push, "manual_pause", {})
    monkeypatch.setattr(swapwatch, "_current", {7: swap(pause=20)})
    asyncio.run(push.on_printer_change(7, {"status": "printing"}, {"status": "paused", "layer": 20}))
    assert notes == []
    asyncio.run(push.on_printer_change(7, {"status": "printing"}, {"status": "paused", "layer": 50}))
    assert notes == ["paused"]


# --- colours on one slot without a swap (warning "shared_slot") -----------------------------------------------------


def test_shared_slots_names_different_colours_on_one_slot():
    (s,) = swaps.shared_slots([3, 0, 1, 2, 3], [RED, GREEN, BLUE, YELLOW, PINK])
    assert s == {"tool": 3, "filaments": [[0], [4]], "colors": [RED, PINK]}


def test_shared_slots_keeps_the_same_colour_unused_and_unknown_silent():
    assert swaps.shared_slots([0, 0], [RED, "#FE0101"]) == []  # similar colours: the same spool
    assert swaps.shared_slots([0, 1, 0], [RED, GREEN, PINK], used=[0, 1]) == []  # pink isn't on this plate
    assert swaps.shared_slots([0, 0], [RED, None]) == []  # no colour in the file
    assert swaps.shared_slots([0, -1], [RED, PINK]) == []


def test_slice_warning_only_without_swaps(tmp_path):
    job = slicer.SliceJob(tmp_path / "m.stl", "m.stl", "snapmaker_u1", tmp_path)
    assert slicer._warnings(job, used=[0, 1]) == {}
    job.shared_check = {"mapping": [0, 0], "colors": [RED, PINK]}
    (w,) = slicer._warnings(job, used=[0, 1])["warnings"]
    assert w["code"] == "shared_slot" and w["slots"][0]["tool"] == 0
    assert slicer._warnings(job, used=[0]) == {}


def test_swaps_on_needs_the_request_and_the_printer(client, bambu):
    from app.printing.slices import SliceIn, swaps_on

    body = SliceIn(file_id=1, printer_id=bambu["pid"], swap=True)
    assert swaps_on(body, bambu["pid"])  # the P1S swaps live
    assert not swaps_on(body.model_copy(update={"swap": False}), bambu["pid"])
    bambu["a"].protocol = "prusalink"  # a printer without swaps
    assert not swaps_on(body, bambu["pid"])
    assert not swaps_on(body, 999)


def test_slice_job_gets_the_models_own_colours_without_swaps(client, bambu, tmp_path):
    from app.printing import slices
    from app.printing.slices import SliceIn

    wanted = [{"color": c} for c in (RED, GREEN, BLUE, YELLOW, PINK)]
    off = SliceIn(file_id=1, printer_id=bambu["pid"], swap=False)
    check = slices.shared_check(off, bambu["pid"], [3, 0, 1, 2, 3], wanted)
    assert check == {"mapping": [3, 0, 1, 2, 3], "colors": [RED, GREEN, BLUE, YELLOW, PINK]}
    assert slices.shared_check(off.model_copy(update={"swap": True}), bambu["pid"], [3, 0, 1, 2, 3], wanted) is None
    # the spools' colours go to the slicer (filament_colors), the check keeps the file's: red stays red here
    spools = tools((PINK, GREEN, BLUE, YELLOW))
    assert filament_colors(spools, [3, 0, 1, 2, 3], wanted)[0] == YELLOW
    job = slicer.SliceJob(tmp_path / "m.stl", "m.stl", "bambu_p1s", tmp_path, shared_check=check)
    (s,) = slicer._warnings(job, used=[0, 1, 2, 3, 4])["warnings"][0]["slots"]
    assert s["tool"] == 3 and s["colors"] == [RED, PINK]


def test_start_reports_the_shared_slot_warning(client, bambu):
    """Not refused: the API client gets the warning with the job."""
    _set_mapping(bambu["sid"], [0, 1, 2, 3, 1], swap=False)
    warning = {"code": "shared_slot", "slots": [{"tool": 1, "filaments": [[1], [4]], "colors": [GREEN, PINK]}]}
    conn = db.connect()
    try:
        res = json.loads(conn.execute("SELECT result FROM slices WHERE id = ?", (bambu["sid"],)).fetchone()[0])
        res["warnings"] = [{"code": "orca", "msg": "x"}, warning]
        conn.execute("UPDATE slices SET result = ? WHERE id = ?", (json.dumps(res), bambu["sid"]))
        conn.commit()
    finally:
        conn.close()
    r = client.post("/api/jobs", json={"slice_id": bambu["sid"], "action": "print", "plate_confirmed": True})
    assert r.status_code == 200 and r.json()["warnings"] == [warning]
    assert bambu["sent"]
    # an uploaded job started later reports it as well
    job = client.post("/api/jobs", json={"slice_id": bambu["sid"], "action": "upload"}).json()
    conn = db.connect()
    try:
        conn.execute("UPDATE jobs SET status = 'uploaded' WHERE id = ?", (job["id"],))
        conn.commit()
    finally:
        conn.close()
    r = client.post(f"/api/jobs/{job['id']}/start", json={"plate_confirmed": True})
    assert r.status_code == 200 and r.json()["warnings"] == [warning]
    _set_mapping(bambu["sid"], [1, 1, 2, 3, 0])  # with the swap: no warning in the slice, none with the job
    conn = db.connect()
    try:
        conn.execute("UPDATE slices SET result = ? WHERE id = ?", (json.dumps({**res, "warnings": []}), bambu["sid"]))
        conn.commit()
    finally:
        conn.close()
    r = client.post("/api/jobs", json={"slice_id": bambu["sid"], "action": "upload"})
    assert r.status_code == 200 and "warnings" not in r.json()
