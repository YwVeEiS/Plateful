"""Print in one step: after slicing the server starts (or holds) the job itself (printing.run_then)."""
import asyncio
import json

from fastapi import HTTPException

from app import db, printing, push, stats


def _slice(conn, user_id, then, result=None, status="done"):
    if not conn.execute("SELECT 1 FROM files WHERE id = 1").fetchone():
        conn.execute("INSERT INTO files(id, user_id, name, ext, size, sha256) VALUES (1, ?, 'a.3mf', '.3mf', 1, 'x')",
                     (user_id,))
    cur = conn.execute("INSERT INTO slices(file_id, user_id, model, params, status, result) VALUES (1,?,?,?,?,?)",
                       (user_id, "snapmaker_u1", json.dumps({"mapping": [0]}), status, json.dumps(result or {})))
    sid = cur.lastrowid
    if then is not None:
        then = {"action": "print", "options": {}, "plate_confirmed": False, "group": [sid], "state": "waiting", **then}
        conn.execute("UPDATE slices SET params = ? WHERE id = ?", (json.dumps({"mapping": [0], "then": then}), sid))
    return sid


def _then(sid):
    conn = db.connect()
    try:
        return json.loads(conn.execute("SELECT params FROM slices WHERE id = ?", (sid,)).fetchone()[0]).get("then")
    finally:
        conn.close()


def _setup(monkeypatch, short=(), fail=None):
    calls, notes = [], []

    async def new_job(conn, s, user_id, action, options, plate_confirmed):
        if fail:
            raise HTTPException(409, {"code": fail})
        calls.append((s["id"], action))
        return {"id": 100 + len(calls)}

    async def estimate(conn, s):
        return {"short": list(short)}

    async def notify(*a, **kw):
        notes.append(a)
        return 0

    monkeypatch.setattr(printing, "_new_job", new_job)
    monkeypatch.setattr(stats, "estimate", estimate)
    monkeypatch.setattr(push, "notify", notify)
    return calls, notes


def test_starts_and_queues_further_plates(client, admin, monkeypatch):
    calls, notes = _setup(monkeypatch)
    conn = db.connect()
    a = _slice(conn, admin["id"], None)
    b = _slice(conn, admin["id"], None)
    main = _slice(conn, admin["id"], {})
    conn.execute("UPDATE slices SET params = json_set(params, '$.then.group', json(?)) WHERE id = ?",
                 (json.dumps([main, a, b]), main))
    conn.close()
    asyncio.run(printing.run_then(main))
    assert calls == [(main, "print"), (a, "queue"), (b, "queue")]
    t = _then(main)
    assert t["state"] == "started" and t["jobs"] == [101, 102, 103] and not notes
    # only once
    asyncio.run(printing.run_then(main))
    assert len(calls) == 3


def test_held_on_warnings(client, admin, monkeypatch):
    calls, notes = _setup(monkeypatch, short=[{"spool_id": 1}])
    conn = db.connect()
    sid = _slice(conn, admin["id"], {})
    soft = _slice(conn, admin["id"], {}, result={"warnings": [{"code": "nozzle_too_soft"}]})
    conn.close()
    asyncio.run(printing.run_then(sid))
    asyncio.run(printing.run_then(soft))
    assert not calls
    assert _then(sid)["state"] == "held" and _then(sid)["reason"] == "spool_short"
    assert _then(soft)["reason"] == "nozzle_too_soft"
    assert len(notes) == 2


def test_held_when_printer_cannot_start(client, admin, monkeypatch):
    calls, notes = _setup(monkeypatch, fail="plate_not_clear")
    conn = db.connect()
    sid = _slice(conn, admin["id"], {})
    failed = _slice(conn, admin["id"], None, status="failed")
    with_failed = _slice(conn, admin["id"], {})
    conn.execute("UPDATE slices SET params = json_set(params, '$.then.group', json(?)) WHERE id = ?",
                 (json.dumps([with_failed, failed]), with_failed))
    conn.close()
    asyncio.run(printing.run_then(sid))
    asyncio.run(printing.run_then(with_failed))
    assert _then(sid)["reason"] == "plate_not_clear"
    assert _then(with_failed)["reason"] == "slice_failed"


def test_without_then_nothing_happens(client, admin, monkeypatch):
    calls, notes = _setup(monkeypatch)
    conn = db.connect()
    sid = _slice(conn, admin["id"], None)
    conn.close()
    asyncio.run(printing.run_then(sid))
    assert not calls and not notes


def test_cancel_drops_the_start(client, admin, monkeypatch):
    calls, notes = _setup(monkeypatch)
    conn = db.connect()
    sid = _slice(conn, admin["id"], {}, status="slicing")
    conn.close()
    r = client.post(f"/api/slices/{sid}/cancel")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled" and r.json()["params"]["then"]["state"] == "cancelled"
    asyncio.run(printing.run_then(sid))
    assert not calls
