"""Fehlererkennung: Bewertung, Warnen, Pausieren, Bild-Bereitstellung, Einstellungen."""
import pytest

from app import db, detect, push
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


@pytest.fixture()
def printer(client, admin, monkeypatch):
    conn = db.connect()
    try:
        pid = conn.execute("INSERT INTO printers(name, model, protocol, host) VALUES ('U1', 'm', 'moonraker', 'x')").lastrowid
        conn.commit()
    finally:
        conn.close()
    a = FakeAdapter()
    manager.adapters[pid] = a
    manager.rows[pid] = {"id": pid, "name": "U1", "settings": {}}
    sent = []

    async def fake_notify(kind, title, body, url="#/", tag=None, user_id=None):
        sent.append((kind, title))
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
    """Bilder mit den gegebenen Summen durchspielen (Warmlaufzeit übersprungen)."""
    import asyncio

    async def go():
        w = None
        for k, v in enumerate(values):
            async def ask(cfg, jpg, v=v):
                return [["failure", v, [1, 2, 3, 4]]] if v else []
            w = await detect.check(pid, CFG, ask, now=t0 + detect.WARMUP + k * detect.INTERVAL + (0 if k else 0))
        return w

    # erster Aufruf legt den Zustand an (Druckbeginn t0), zählt noch nicht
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
    total, boxes = detect.score([["failure", 0.5, [1, 2, 3, 4]], ["x"], ["failure", "a", []], ["failure", 7, [1, 1, 1, 1]]])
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
