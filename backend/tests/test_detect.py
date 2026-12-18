"""Failure detection: scoring, warning, pausing, frame provision, settings."""

import pytest

from app import db, detect, push
from app.live import hub
from app.printers.manager import manager


class FakeAdapter:
    def __init__(self):
        self.state = {"status": "printing", "job_file": "a.gcode", "tools": []}
        self.commands = []

    def camera(self):
        return {"kind": "mjpeg", "url": "http://cam"}

    async def command(self, action):
        self.commands.append(action)
        self.state["status"] = "paused"


NOTES = []  # image and buttons of the notifications sent


@pytest.fixture()
def printer(client, admin, monkeypatch):
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('U1', 'm', 'moonraker', 'x')"
        ).lastrowid
        conn.commit()
    finally:
        conn.close()
    a = FakeAdapter()
    manager.adapters[pid] = a
    manager.rows[pid] = {"id": pid, "name": "U1", "settings": {}}
    sent = []
    NOTES.clear()

    async def fake_notify(kind, title, body, url="#/", tag=None, user_id=None, image=None, actions=None, keep=False):
        sent.append((kind, title))
        NOTES.append({"image": image, "actions": actions})
        return 1

    async def fake_snap(printer_id):
        return b"\xff\xd8jpg"

    monkeypatch.setattr(push, "notify", fake_notify)
    monkeypatch.setattr(detect, "snapshot", fake_snap)
    detect.watches.clear()
    yield pid, a, sent
    manager.adapters.pop(pid, None)
    manager.rows.pop(pid, None)


CFG = {"url": "http://ml", "token": "", "base": "http://p:8321"}


def _run(pid, values, t0=1000.0):
    """Play frames with the given sums (warm-up time skipped)."""
    import asyncio

    async def go():
        w = None
        for k, v in enumerate(values):

            async def ask(cfg, jpg, v=v):
                return [["failure", v, [1, 2, 3, 4]]] if v else []

            w = await detect.check(pid, CFG, ask, now=t0 + detect.WARMUP + k * detect.INTERVAL + (0 if k else 0))
        return w

    # first call creates the state (print start t0), doesn't count yet
    asyncio.run(detect.check(pid, CFG, None, now=t0))
    return asyncio.run(go())


def test_off_by_default(printer):
    pid, a, sent = printer
    import asyncio

    assert asyncio.run(detect.check(pid, CFG, None, now=1)) is None


def test_warn_once(printer):
    pid, a, sent = printer
    manager.rows[pid]["settings"]["detect"] = {"on": True, "action": "notify", "sensitivity": "normal"}
    w = _run(pid, [0.1, 0.2, 0.1, 0.9, 0.9, 0.9, 0.9])
    assert w.warned and not a.commands
    assert [k for k, _ in sent] == ["problem"]
    assert detect.public(pid)["level"] in ("warn", "bad")


def test_quiet_print(printer):
    pid, a, sent = printer
    manager.rows[pid]["settings"]["detect"] = {"on": True, "action": "pause", "sensitivity": "high"}
    w = _run(pid, [0.05, 0.1, 0, 0.1, 0.05])
    assert not w.warned and not sent and not a.commands
    assert detect.public(pid)["level"] == "ok"


def test_pause(printer):
    pid, a, sent = printer
    manager.rows[pid]["settings"]["detect"] = {"on": True, "action": "pause", "sensitivity": "normal"}
    _run(pid, [0.9, 0.95, 0.9, 0.95])
    assert a.commands == ["pause"] and len(sent) == 1 and pid in push.manual_pause


def test_frame_once(client):
    tok = detect.offer_frame(b"JPEG")
    assert client.get(f"/api/detect/frame/{tok}.jpg").content == b"JPEG"
    assert client.get("/api/detect/frame/nope.jpg").status_code == 404


def test_score_ignores_garbage():
    total, boxes = detect.score(
        [["failure", 0.5, [1, 2, 3, 4]], ["x"], ["failure", "a", []], ["failure", 7, [1, 1, 1, 1]]]
    )
    assert total == 0.5 and len(boxes) == 1


def test_settings_hide_token(client, admin):
    r = client.put("/api/admin/settings", json={"detect_url": "http://ml:3333/p/", "detect_token": "geheim"}).json()
    assert r["detect_url"] == "http://ml:3333" and r["detect_token_set"] and "detect_token" not in r
    me = client.get("/api/auth/me").json()
    assert "geheim" not in str(me)
    assert detect.config()["token"] == "geheim"


def test_printer_setting(client, printer):
    pid, a, sent = printer
    r = client.put(f"/api/printers/{pid}/detect", json={"on": True, "action": "pause", "sensitivity": "high"})
    assert r.status_code == 200 and r.json()["on"] and r.json()["action"] == "pause"
    assert client.put(f"/api/printers/{pid}/detect", json={"on": True, "action": "boom"}).status_code == 400


# --- Feature 9: hits with picture, signed links, feedback --------------------------------------


def _hits():
    conn = db.connect()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM detections ORDER BY id")]
    finally:
        conn.close()


def test_pause_keeps_hit_with_picture(printer, tmp_path):
    pid, a, sent = printer
    manager.rows[pid]["settings"]["detect"] = {"on": True, "action": "pause", "sensitivity": "normal"}
    _run(pid, [0.9, 0.95, 0.9, 0.95])
    [h] = _hits()
    assert h["action"] == "pause" and h["printer_id"] == pid and h["score"] > 0.7 and h["feedback"] is None
    assert (tmp_path / "detect" / h["image"]).read_bytes() == b"\xff\xd8jpg"
    assert sent[0][1] == "U1: pausiert – sieht nach Spaghetti aus"
    note = NOTES[0]
    assert note["image"].startswith(f"/api/detect/hits/{h['id']}.jpg?exp=")
    assert [x["action"] for x in note["actions"]] == ["resume", "cancel"]
    assert note["actions"][0]["post"] == f"/api/detections/{h['id']}/feedback"
    assert detect.public(pid)["hit"]["id"] == h["id"]


def test_warn_keeps_hit(printer):
    pid, a, sent = printer
    manager.rows[pid]["settings"]["detect"] = {"on": True, "action": "notify", "sensitivity": "normal"}
    _run(pid, [0.5, 0.5, 0.5, 0.5])
    [h] = _hits()
    assert h["action"] == "warn" and not a.commands
    assert [x["action"] for x in NOTES[0]["actions"]] == ["pause", "false"]


def test_signed_picture(client, printer):
    pid, a, sent = printer
    manager.rows[pid]["settings"]["detect"] = {"on": True, "action": "pause", "sensitivity": "normal"}
    _run(pid, [0.9, 0.95, 0.9, 0.95])
    url = NOTES[0]["image"]
    anon = client.__class__(client.app, headers={"X-Plateful": "1"})  # without the session cookie
    r = anon.get(url)
    assert r.status_code == 200 and r.content == b"\xff\xd8jpg"
    assert anon.get(url.replace("sig=", "sig=0")).status_code == 403
    hid = _hits()[0]["id"]
    assert anon.get(f"/api/detect/hits/{hid}.jpg").status_code == 403
    # a signature for another hit doesn't fit
    other = detect.image_url(hid + 1)
    assert anon.get(other.replace(f"/{hid + 1}.jpg", f"/{hid}.jpg")).status_code == 403
    # sample picture of the test notification
    assert anon.get(detect.image_url(0)).headers["content-type"] == "image/jpeg"


def test_signature_expires(client):
    url = detect.image_url(5, now=1000.0)
    exp = int(url.split("exp=")[1].split("&")[0])
    sig = url.split("sig=")[1]
    assert exp == 1000 + detect.SIG_TTL
    assert detect.check_sig("5", exp, sig, now=exp - 1)
    assert not detect.check_sig("5", exp, sig, now=exp + 1)
    assert not detect.check_sig("6", exp, sig, now=exp - 1)
    assert client.get(url).status_code == 403  # long expired


def test_cleanup(client, printer, tmp_path):
    pid, a, sent = printer
    conn = db.connect()
    try:
        for age, size in ((40, 10), (1, 300), (0, 300)):
            hid = conn.execute(
                "INSERT INTO detections(printer_id, score, action, created_at) "
                "VALUES (?, 0.9, 'warn', datetime('now', ?))",
                (pid, f"-{age} days"),
            ).lastrowid
            d = tmp_path / "detect" / str(pid)
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{hid}.jpg").write_bytes(b"x" * size)
            conn.execute("UPDATE detections SET image = ? WHERE id = ?", (f"{pid}/{hid}.jpg", hid))
        conn.commit()
    finally:
        conn.close()
    assert detect.cleanup(max_bytes=400) == 2  # the 40-day-old one, then the oldest frame above 400 bytes
    hits = _hits()
    assert len(hits) == 2 and hits[0]["image"] is None and hits[1]["image"]
    assert sorted(p.name for p in (tmp_path / "detect" / str(pid)).iterdir()) == [hits[1]["image"].split("/")[1]]


def test_false_alarm_raises_threshold(client, printer):
    pid, a, sent = printer
    manager.rows[pid]["settings"]["detect"] = {"on": True, "action": "pause", "sensitivity": "normal"}
    w = _run(pid, [0.9, 0.95, 0.9, 0.95])
    hid = _hits()[0]["id"]
    r = client.post(f"/api/detections/{hid}/feedback", json={"feedback": "false", "then": "resume"})
    assert r.status_code == 200 and r.json()["feedback"] == "false"
    assert a.commands == ["pause", "resume"]
    assert w.relax == 1 and not w.paused and w.hit is None and "hit" not in detect.public(pid)
    assert detect.thresholds("normal", w.relax) == detect.SENSITIVITY["low"]
    # a second answer to the same hit doesn't relax again
    client.post(f"/api/detections/{hid}/feedback", json={"feedback": "false"})
    assert w.relax == 1


def test_thresholds_beyond_low():
    assert detect.thresholds("high", 1) == detect.SENSITIVITY["normal"]
    w, p = detect.thresholds("low", 1)
    assert w > detect.SENSITIVITY["low"][0] and p > detect.SENSITIVITY["low"][1]
    assert detect.thresholds("low", 2)[1] > p


def test_feedback_real_cancels_and_lists(client, printer):
    pid, a, sent = printer
    manager.rows[pid]["settings"]["detect"] = {"on": True, "action": "pause", "sensitivity": "normal"}
    _run(pid, [0.9, 0.95, 0.9, 0.95])
    hid = _hits()[0]["id"]
    assert client.post(f"/api/detections/{hid}/feedback", json={"feedback": "maybe"}).status_code == 400
    assert client.post("/api/detections/999/feedback", json={"feedback": "real"}).status_code == 404
    assert (
        client.post(f"/api/detections/{hid}/feedback", json={"feedback": "real", "then": "cancel"}).status_code == 200
    )
    assert a.commands[-1] == "cancel"
    items = client.get(f"/api/printers/{pid}/detections").json()["detections"]
    assert items[0]["id"] == hid and items[0]["feedback"] == "real" and items[0]["boxes"][0]["box"] == [1, 2, 3, 4]
    assert items[0]["image_url"].startswith(f"/api/detect/hits/{hid}.jpg")


def test_add_printer_defaults(client, admin, monkeypatch):
    from app.printers import api, moonraker

    async def ok(*a, **k):
        return True

    async def no_reload(pid):
        manager.rows[pid] = {"id": pid, "name": "x", "settings": {}}

    monkeypatch.setattr(moonraker, "probe", ok)
    monkeypatch.setattr(manager, "reload", no_reload)
    monkeypatch.setattr(manager, "public", lambda pid: {"id": pid})

    def settings(pid):
        conn = db.connect()
        try:
            import json

            return json.loads(conn.execute("SELECT settings FROM printers WHERE id = ?", (pid,)).fetchone()[0])
        finally:
            conn.close()

    body = {"name": "U1", "model": "snapmaker_u1", "host": "192.0.2.7"}
    pid = client.post("/api/printers", json=body).json()["id"]
    assert settings(pid)["detect"] == {"on": False, "action": "pause", "sensitivity": "normal"}
    client.put("/api/admin/settings", json={"detect_url": "http://ml:3333"})
    pid2 = client.post("/api/printers", json=body).json()["id"]
    assert settings(pid2)["detect"] == {"on": True, "action": "pause", "sensitivity": "normal"}
    assert api  # keep import
    for p in (pid, pid2):
        manager.rows.pop(p, None)


def test_push_payload_and_notice_with_picture(client, admin, monkeypatch):
    import asyncio
    import json

    payloads = []
    monkeypatch.setattr(push, "public_key", lambda: "k")
    monkeypatch.setattr(push, "_send_one", lambda sub, payload: payloads.append(json.loads(payload)) or 201)
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO push_subs(user_id, endpoint, p256dh, auth, prefs) VALUES (?, 'https://x/1', 'p', 'a', '{}')",
            (admin["id"],),
        )
        conn.commit()
    finally:
        conn.close()
    acts = detect.actions(7, paused=True)
    last = client.get("/api/push/notices?after=-1").json()["last"]
    assert (
        asyncio.run(
            push.notify(
                "problem",
                "P1S: pausiert",
                "…",
                "#/printer/1",
                "detect-1",
                image="/api/detect/hits/7.jpg?exp=1&sig=x",
                actions=acts,
            )
        )
        == 1
    )
    assert payloads[0]["image"] == "/api/detect/hits/7.jpg?exp=1&sig=x" and payloads[0]["actions"] == acts
    n = client.get(f"/api/push/notices?after={last}").json()["notices"][-1]
    assert n["image"].startswith("/api/detect/hits/7.jpg") and n["actions"][0]["action"] == "resume"
    # without a picture: payload and notice as before
    asyncio.run(push.notify("finished", "fertig", "…"))
    assert "image" not in payloads[-1] and "actions" not in payloads[-1]
    n = client.get(f"/api/push/notices?after={last}").json()["notices"][-1]
    assert "image" not in n and n["actions"] == []


def test_push_test_with_picture(client, admin, monkeypatch):
    monkeypatch.setattr(push, "public_key", lambda: None)  # no Web Push, only the notice (Android)
    last = client.get("/api/push/notices?after=-1").json()["last"]
    assert client.post("/api/push/test", json={"image": True}).status_code == 200
    n = client.get(f"/api/push/notices?after={last}").json()["notices"][-1]
    assert n["image"].startswith("/api/detect/hits/0.jpg") and len(n["actions"]) == 2
    assert client.post(n["actions"][0]["post"], json=n["actions"][0]["body"]).status_code == 200
    n = client.get(f"/api/push/notices?after={last}").json()["notices"][-1]
    assert "resume" in n["body"]


def test_live_event_on_hit_and_answer(client, printer, monkeypatch):
    """A hit and its answer each send a small "detection" live event: the banner reloads instead of polling."""
    pid, a, sent = printer
    events = []

    async def fake_broadcast(msg):
        events.append(msg)

    monkeypatch.setattr(hub, "broadcast", fake_broadcast)
    manager.rows[pid]["settings"]["detect"] = {"on": True, "action": "pause", "sensitivity": "normal"}
    _run(pid, [0.9, 0.95, 0.9, 0.95])
    assert events == [{"type": "detection", "printer_id": pid}]
    hid = _hits()[0]["id"]
    client.post(f"/api/detections/{hid}/feedback", json={"feedback": "false"})
    assert len(events) == 2
