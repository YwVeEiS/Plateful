"""History, statistics and cost estimate."""
import json

from app import db


def _seed():
    conn = db.connect()
    try:
        pid = conn.execute("INSERT INTO printers(name, model, protocol, host) VALUES ('U1', 'm', 'moonraker', 'x')"
                           ).lastrowid
        fid = conn.execute("INSERT INTO files(user_id, name, ext, size, sha256) VALUES (1, 'clip.stl', '.stl', 1, 'x')"
                           ).lastrowid
        res = {"grams": [10.0, 5.0], "seconds": 3600, "filament_types": ["PLA", "PETG"],
               "filament_colours": ["#FF0000", "#FFFFFF"]}
        sid = conn.execute("INSERT INTO slices(file_id, user_id, printer_id, model, status, result, params) "
                           "VALUES (?, 1, ?, 'm', 'done', ?, ?)",
                           (fid, pid, json.dumps(res), json.dumps({"mapping": [0, 1]}))).lastrowid
        jobs = []
        for name, status, start, end in [
            ("Clip", "done", "2026-11-01 10:00:00", "2026-11-01 11:00:00"),
            ("Clip", "failed", "2026-11-02 10:00:00", "2026-11-02 10:30:00"),
            ("Haken", "done", "2026-10-05 08:00:00", "2026-10-05 10:00:00"),
            ("Nie gestartet", "cancelled", None, "2026-11-03 10:00:00"),
        ]:
            jobs.append(conn.execute(
                "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, started_at, finished_at) "
                "VALUES (?, ?, 1, ?, ?, ?, ?)", (sid, pid, name, status, start, end)).lastrowid)
        # first job has real usage with a spool price
        conn.execute("INSERT INTO spool_usage(job_id, printer_id, spool_id, tool, filament, material, color, grams, "
                     "cost, booked) VALUES (?, ?, 7, 0, 0, 'PLA', '#FF0000', 10, 0.25, 1)", (jobs[0], pid))
        conn.execute("INSERT INTO spool_usage(job_id, printer_id, spool_id, tool, filament, material, color, grams, "
                     "cost, booked) VALUES (?, ?, NULL, 0, 0, 'PLA', '#FF0000', 3, 0.06, 1)", (jobs[1], pid))
        conn.commit()
    finally:
        conn.close()
    return pid, sid, jobs


def test_history_and_stats(client, admin):
    pid, sid, jobs = _seed()
    h = client.get("/api/history").json()
    assert [i["name"] for i in h["items"]] == ["Clip", "Clip", "Haken"]  # never started doesn't count
    first = h["items"][0]
    assert first["status"] == "failed" and first["seconds"] == 1800 and first["grams"] == 3
    haken = h["items"][2]
    assert haken["estimated"] and haken["grams"] == 15 and haken["cost"] == 0.3  # 20 €/kg default
    page = client.get("/api/history", params={"limit": 1}).json()
    assert page["more"] and len(page["items"]) == 1
    nxt = client.get("/api/history", params={"limit": 5, "before": page["items"][0]["id"]}).json()
    assert [i["name"] for i in nxt["items"]] == ["Clip", "Haken"]

    s = client.get("/api/stats", params={"days": 0}).json()
    t = s["totals"]
    assert t["prints"] == 3 and t["done"] == 2 and t["failed"] == 1 and t["seconds"] == 3600 + 1800 + 7200
    assert t["grams"] == 28 and t["cost"] == 0.61 and t["success_rate"] == 0.667
    assert [m["material"] for m in s["materials"]] == ["PLA", "PETG"]
    assert s["materials"][0]["grams"] == 23 and s["materials"][0]["colors"][0]["color"] == "#FF0000"
    assert [m["month"] for m in s["months"]] == ["2026-10", "2026-11"]
    assert s["top"][0] == {"name": "Clip", "prints": 2, "file_id": s["top"][0]["file_id"]}
    assert s["printers"][0]["name"] == "U1"


def test_slice_cost_default_price(client, admin):
    pid, sid, _ = _seed()
    client.put("/api/admin/settings", json={"price_per_kg": 25})
    c = client.get(f"/api/slices/{sid}/cost").json()
    assert c["cost"] == 0.38 and c["currency"] == "EUR" and [f["cost"] for f in c["filaments"]] == [0.25, 0.12]


def test_slice_cost_short_spool(client, admin, monkeypatch):
    """Spoolman (mocked) says a spool has too little left: named with its slot and the missing grams."""
    from app import spools
    from app.printers.manager import manager

    pid, sid, _ = _seed()
    client.put("/api/admin/settings", json={"spoolman_url": "http://spoolman.test"})

    async def all_spools(force=False):
        return [{"id": 7, "remaining_weight": 4.0}, {"id": 8, "remaining_weight": 500.0}]

    monkeypatch.setattr(spools, "all_spools", all_spools)
    tools = [{"index": 0, "label": "1", "spool_id": 7}, {"index": 1, "label": "2", "spool_id": 8}]
    class Fake:
        state = {"tools": tools}

        async def stop(self):
            pass

    monkeypatch.setitem(manager.adapters, pid, Fake())
    c = client.get(f"/api/slices/{sid}/cost").json()
    assert c["short"] == [{"spool_id": 7, "need": 10.0, "left": 4.0, "missing": 6.0, "slot": "1"}]


def test_power_defaults():
    from app.engine import catalog

    assert catalog.power_watts("bambu_p1s") == 110 and catalog.power_watts("bambu_x1c") == 120
    assert catalog.power_watts("snapmaker_u1") == 130
    assert catalog.power_watts("Prusa CORE One") == 90 and catalog.power_watts("Prusa MK4S") == 90   # by name
    assert catalog.power_watts("unknown") == catalog.POWER_W_DEFAULT == 120
    assert catalog.power_watts(None) == 120


def test_power_per_job_and_totals(client, admin):
    """Electricity = watts × real print time × price; model 'm' is unknown → 120 W default, price 0.35 €/kWh."""
    pid, sid, jobs = _seed()
    items = client.get("/api/history").json()["items"]
    failed = items[0]   # 30 min: 0.06 kWh → 0.021 €
    assert failed["power_w"] == 120 and failed["energy_kwh"] == 0.06 and failed["energy_cost"] == 0.02
    assert failed["cost_total"] == round(failed["cost"] + 0.021, 2)
    s = client.get("/api/stats", params={"days": 0}).json()
    t = s["totals"]
    # 3.5 h at 120 W = 0.42 kWh → 0.147 €; filament 0.61 €
    assert t["energy_kwh"] == 0.42 and t["energy_cost"] == 0.15 and t["cost_total"] == 0.76
    assert s["price_per_kwh"] == 0.35
    p = s["printers"][0]
    assert p["energy_kwh"] == 0.42 and p["success_rate"] == 0.667 and p["cost_avg"] == round(0.757 / 3, 2)
    months = {m["month"]: m for m in s["months"]}
    assert months["2026-10"]["energy_kwh"] == 0.24 and months["2026-10"]["cost_total"] == round(0.3 + 0.084, 2)


def test_power_own_watts_and_price(client, admin):
    """Own watts of the printer and another price change the (not stored) values, also of old prints."""
    pid, sid, jobs = _seed()
    r = client.patch(f"/api/printers/{pid}", json={"power_w": 200})
    assert r.status_code == 200, r.text
    client.put("/api/admin/settings", json={"price_per_kwh": 0.5})
    t = client.get("/api/stats", params={"days": 0}).json()["totals"]
    assert t["energy_kwh"] == 0.7 and t["energy_cost"] == 0.35   # 3.5 h × 200 W, 0.5 €/kWh
    # 0 = back to the model default
    client.patch(f"/api/printers/{pid}", json={"power_w": 0})
    conn = db.connect()
    try:
        settings = json.loads(conn.execute("SELECT settings FROM printers WHERE id = ?", (pid,)).fetchone()[0] or "{}")
    finally:
        conn.close()
    assert "power_w" not in settings
    assert client.get("/api/stats", params={"days": 0}).json()["totals"]["energy_kwh"] == 0.42


def test_power_limits(client, admin):
    pid, _, _ = _seed()
    assert client.patch(f"/api/printers/{pid}", json={"power_w": -5}).status_code == 422
    assert client.patch(f"/api/printers/{pid}", json={"power_w": 5000}).status_code == 422
    assert client.put("/api/admin/settings", json={"price_per_kwh": -1}).status_code == 422


def test_slice_cost_with_power(client, admin):
    """Preview: planned time (1 h) × 120 W × 0.35 €/kWh = 0.042 € on top of the filament."""
    pid, sid, _ = _seed()
    c = client.get(f"/api/slices/{sid}/cost").json()
    assert c["power_w"] == 120 and c["energy_kwh"] == 0.12 and c["energy_cost"] == 0.04
    assert c["cost_total"] == round(c["cost"] + 0.042, 2)
