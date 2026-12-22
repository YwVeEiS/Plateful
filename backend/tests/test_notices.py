"""Notices for apps without Web Push (push.py, GET /api/push/notices)."""

import asyncio

from app import push
from app.printers.manager import manager


def test_notices_after_id(client, admin, monkeypatch):
    monkeypatch.setattr(push, "public_key", lambda: None)  # no Web Push here
    assert client.get("/api/push/notices").json() == {"notices": [], "last": 0}
    asyncio.run(push.notify("finished", "P1S: fertig", "„Box“ ist fertig.", "#/printer/2", "printer-2"))
    asyncio.run(push.notify("problem", "Nur für andere", "x", user_id=999))
    asyncio.run(push.notify("test", "Plateful", "Test"))  # tests stay out
    r = client.get("/api/push/notices", params={"after": 0}).json()
    assert [n["title"] for n in r["notices"]] == ["P1S: fertig"] and r["notices"][0]["url"] == "#/printer/2"
    assert client.get("/api/push/notices", params={"after": r["last"]}).json()["notices"] == []
    assert client.get("/api/push/notices").json()["last"] == r["last"]


def test_printer_reports_are_readable(client, admin, monkeypatch):
    monkeypatch.setattr(push, "public_key", lambda: None)
    manager.rows[5] = {"name": "Bela"}
    try:
        asyncio.run(
            push.on_printer_change(
                5, {"status": "printing"}, {"status": "paused", "error": "bambu_03008009", "job_name": "Box_3"}
            )
        )
        asyncio.run(push.on_printer_change(5, {"status": "printing"}, {"status": "error", "error": "bambu_07FF8011"}))
    finally:
        manager.rows.pop(5)
    bodies = [n["body"] for n in client.get("/api/push/notices", params={"after": 0}).json()["notices"]]
    assert bodies == ["„Box“ wurde angehalten (Das Druckbett heizt nicht richtig).", "Meldung am Drucker (07FF-8011)"]
