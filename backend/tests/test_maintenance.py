"""Maintenance reminders (B6): counters from the print history, done, intervals, reminder after a print."""

import asyncio
import json

from app import db, maintenance, push


def _printer(model="snapmaker_u1"):
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('U1', ?, 'moonraker', 'x')", (model,)
        ).lastrowid
        fid = conn.execute(
            "INSERT INTO files(user_id, name, ext, size, sha256) VALUES (1, 'a.stl', '.stl', 1, 'x')"
        ).lastrowid
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, status, result, params) "
            "VALUES (?, 1, ?, 'm', 'done', '{}', '{}')",
            (fid, pid),
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    return pid, sid


def _jobs(pid, sid, n, hours=1.0, status="done", day="2026-11-01"):
    conn = db.connect()
    ids = []
    try:
        for _i in range(n):
            ids.append(
                conn.execute(
                    "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, started_at, finished_at) "
                    "VALUES (?, ?, 1, 'x', ?, ?, datetime(?, ?))",
                    (sid, pid, status, f"{day} 00:00:00", f"{day} 00:00:00", f"+{int(hours * 3600)} seconds"),
                ).lastrowid
            )
        conn.commit()
    finally:
        conn.close()
    return ids


def _task(st, tid):
    return next(t for t in st["tasks"] if t["id"] == tid)


def test_counters_done_and_interval(client, admin):
    pid, sid = _printer()
    _jobs(pid, sid, 9, hours=2)
    _jobs(pid, sid, 1, status="cancelled", hours=0.5)
    st = client.get(f"/api/printers/{pid}/maintenance").json()
    bed, nozzle = _task(st, "bed"), _task(st, "nozzle")
    assert bed["used"] == 10 and bed["interval"] == 10 and bed["due"]
    assert nozzle["used"] == 18.5 and not nozzle["due"] and nozzle["unit"] == "hours"
    assert _task(st, "hotend")["tool_offset"] is True and "used" not in _task(st, "hotend")
    assert st["due"] == ["bed"]

    st = client.post(f"/api/printers/{pid}/maintenance/bed/done").json()
    assert _task(st, "bed")["used"] == 0 and not _task(st, "bed")["due"] and _task(st, "bed")["done_at"]
    assert _task(st, "nozzle")["used"] == 18.5  # other tasks keep counting

    st = client.put(f"/api/printers/{pid}/maintenance/nozzle", json={"interval": 15}).json()
    assert _task(st, "nozzle")["interval"] == 15 and _task(st, "nozzle")["due"]
    st = client.put(f"/api/printers/{pid}/maintenance/nozzle", json={"interval": 0}).json()
    assert not _task(st, "nozzle")["due"]  # 0 = no reminder
    st = client.put(f"/api/printers/{pid}/maintenance/nozzle", json={"interval": None}).json()
    assert _task(st, "nozzle")["interval"] == 200

    assert client.put(f"/api/printers/{pid}/maintenance/hotend", json={"interval": 5}).status_code == 400
    assert client.put(f"/api/printers/{pid}/maintenance/bed", json={"interval": 5000}).status_code == 400
    assert client.post(f"/api/printers/{pid}/maintenance/oil/done").status_code == 404
    assert client.get("/api/printers/999/maintenance").status_code == 404


def test_bambu_has_no_tool_offset_hint(client, admin):
    pid, _ = _printer("bambu_p1s")
    st = client.get(f"/api/printers/{pid}/maintenance").json()
    assert _task(st, "hotend")["tool_offset"] is False


def test_bad_adhesion_rating_makes_the_bed_due(client, admin):
    pid, sid = _printer()
    jid = _jobs(pid, sid, 1)[0]
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO print_feedback(job_id, user_id, rating, problems) VALUES (?, 1, 'bad', ?)",
            (jid, json.dumps([{"id": "stringing", "detail": None}])),
        )
        conn.commit()
    finally:
        conn.close()
    assert not _task(client.get(f"/api/printers/{pid}/maintenance").json(), "bed")["due"]
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO print_feedback(job_id, user_id, rating, problems) VALUES (?, 1, 'bad', ?)",
            (jid, json.dumps([{"id": "bed_adhesion", "detail": "start"}])),
        )
        conn.commit()
    finally:
        conn.close()
    bed = _task(client.get(f"/api/printers/{pid}/maintenance").json(), "bed")
    assert bed["due"] and bed["reason"] == "adhesion"
    client.post(f"/api/printers/{pid}/maintenance/bed/done")
    assert not _task(client.get(f"/api/printers/{pid}/maintenance").json(), "bed")["due"]


def test_reminder_once_after_a_print_never_during_one(client, admin, monkeypatch):
    pid, sid = _printer()
    sent = []

    async def fake(kind, printer_id, title, body, **kw):
        sent.append((kind, printer_id, title, body))
        return 1

    monkeypatch.setattr(push, "notify_printer", fake)
    run = lambda prev, cur: asyncio.run(maintenance.on_printer_change(pid, {"status": prev}, {"status": cur}))  # noqa: E731

    _jobs(pid, sid, 10)
    run("idle", "printing")  # print starts: nothing
    run("printing", "paused")  # still a print: nothing
    assert not sent
    run("printing", "finished")
    assert sent == [
        ("maintenance", pid, "Wartung fällig", "Druckbett reinigen. Wenn erledigt, auf der Druckerseite abhaken.")
    ]
    run("printing", "finished")  # only once per round
    assert len(sent) == 1
    client.post(f"/api/printers/{pid}/maintenance/bed/done")
    _jobs(pid, sid, 10, day="2099-01-01")
    run("printing", "idle")  # cancelled print ends too
    assert len(sent) == 2


def test_notify_printer_uses_own_kind_tag_and_url(client, admin, monkeypatch):
    calls = []

    async def fake(kind, title, body, url="#/", tag=None, **kw):
        calls.append((kind, title, url, tag))
        return 0

    monkeypatch.setattr(push, "notify", fake)
    asyncio.run(push.notify_printer("maintenance", 7, "Wartung fällig", "x"))
    assert calls == [("maintenance", "Drucker: Wartung fällig", "#/printer/7", "printer-7-maintenance")]
    assert "maintenance" in push.KINDS
