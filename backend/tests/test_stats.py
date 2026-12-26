"""History, statistics and cost estimate."""

import asyncio
import json

from app import db


def _seed():
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('U1', 'm', 'moonraker', 'x')"
        ).lastrowid
        fid = conn.execute(
            "INSERT INTO files(user_id, name, ext, size, sha256) VALUES (1, 'clip.stl', '.stl', 1, 'x')"
        ).lastrowid
        res = {
            "grams": [10.0, 5.0],
            "seconds": 3600,
            "filament_types": ["PLA", "PETG"],
            "filament_colours": ["#FF0000", "#FFFFFF"],
        }
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, status, result, params) "
            "VALUES (?, 1, ?, 'm', 'done', ?, ?)",
            (fid, pid, json.dumps(res), json.dumps({"mapping": [0, 1]})),
        ).lastrowid
        jobs = []
        for name, status, start, end in [
            ("Clip", "done", "2026-11-01 10:00:00", "2026-11-01 11:00:00"),
            ("Clip", "failed", "2026-11-02 10:00:00", "2026-11-02 10:30:00"),
            ("Haken", "done", "2026-10-05 08:00:00", "2026-10-05 10:00:00"),
            ("Nie gestartet", "cancelled", None, "2026-11-03 10:00:00"),
        ]:
            jobs.append(
                conn.execute(
                    "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, started_at, finished_at) "
                    "VALUES (?, ?, 1, ?, ?, ?, ?)",
                    (sid, pid, name, status, start, end),
                ).lastrowid
            )
        # first job has real usage rows (one from the former Spoolman integration with a spool id)
        conn.execute(
            "INSERT INTO spool_usage(job_id, printer_id, spool_id, tool, filament, material, color, grams, "
            "cost, booked) VALUES (?, ?, 7, 0, 0, 'PLA', '#FF0000', 10, 0.25, 1)",
            (jobs[0], pid),
        )
        conn.execute(
            "INSERT INTO spool_usage(job_id, printer_id, spool_id, tool, filament, material, color, grams, "
            "cost, booked) VALUES (?, ?, NULL, 0, 0, 'PLA', '#FF0000', 3, 0.06, 1)",
            (jobs[1], pid),
        )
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


def test_record_job_usage_once_and_share(client, admin, monkeypatch):
    """At the end of a job the grams per filament are recorded once, priced with the default price, and only the
    printed share of a cancelled job."""
    from app import usage
    from app.printers.manager import manager

    client.put("/api/admin/settings", json={"price_per_kg": 30})
    pid, sid, jobs = _seed()
    tools = [{"index": 0, "label": "1", "type": "PLA", "color": "#FF0000"}, {"index": 1, "label": "2", "type": "PETG"}]

    class Fake:
        state = {"tools": tools}

        async def stop(self):
            pass

    monkeypatch.setitem(manager.adapters, pid, Fake())
    conn = db.connect()
    try:
        for j in jobs[2:]:
            conn.execute("UPDATE jobs SET mapping = '[0, 1]' WHERE id = ?", (j,))
        conn.commit()
    finally:
        conn.close()
    asyncio.run(usage.record_job(jobs[2], 1.0))
    asyncio.run(usage.record_job(jobs[2], 1.0))  # not twice
    asyncio.run(usage.record_job(jobs[3], 0.5))
    conn = db.connect()
    try:
        u = [
            dict(r)
            for r in conn.execute(
                "SELECT job_id, tool, material, grams, cost FROM spool_usage WHERE job_id IN (?, ?) ORDER BY id",
                (jobs[2], jobs[3]),
            )
        ]
    finally:
        conn.close()
    assert u == [
        {"job_id": jobs[2], "tool": 0, "material": "PLA", "grams": 10.0, "cost": 0.3},
        {"job_id": jobs[2], "tool": 1, "material": "PETG", "grams": 5.0, "cost": 0.15},
        {"job_id": jobs[3], "tool": 0, "material": "PLA", "grams": 5.0, "cost": 0.15},
        {"job_id": jobs[3], "tool": 1, "material": "PETG", "grams": 2.5, "cost": 0.075},
    ]


def test_power_defaults():
    from app.engine import catalog

    assert catalog.power_watts("bambu_p1s") == 110 and catalog.power_watts("bambu_x1c") == 120
    assert catalog.power_watts("snapmaker_u1") == 130
    assert catalog.power_watts("Prusa CORE One") == 90 and catalog.power_watts("Prusa MK4S") == 90  # by name
    assert catalog.power_watts("unknown") == catalog.POWER_W_DEFAULT == 120
    assert catalog.power_watts(None) == 120


def test_power_per_job_and_totals(client, admin):
    """Electricity = watts × real print time × price; model 'm' is unknown → 120 W default, price 0.35 €/kWh."""
    pid, sid, jobs = _seed()
    items = client.get("/api/history").json()["items"]
    failed = items[0]  # 30 min: 0.06 kWh → 0.021 €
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
    assert t["energy_kwh"] == 0.7 and t["energy_cost"] == 0.35  # 3.5 h × 200 W, 0.5 €/kWh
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


def _seed_many(n: int = 400):
    """Varied jobs: several printers (own watts or model default), 1-3 filaments, months, ratings, jobs without
    usage rows (estimate from the slicer), failed and cancelled prints, missing material/colour/cost."""
    import random

    from app import config

    rnd = random.Random(7)
    conn = db.connect()
    try:
        printers = [
            conn.execute(
                "INSERT INTO printers(name, model, protocol, host, settings) VALUES (?, ?, 'moonraker', 'x', ?)",
                (name, model, json.dumps(st)),
            ).lastrowid
            for name, model, st in [
                ("U1", "snapmaker-u1", {}),
                ("P1S", "m", {"power_w": 140}),
                ("X1C", "bambu-x1c", {"power_w": 0}),
            ]
        ]
        files = [
            conn.execute(
                "INSERT INTO files(user_id, name, ext, size, sha256, deleted_at) VALUES (1, ?, '.3mf', 1, 'x', ?)",
                (f"m{i}.3mf", "2026-01-01" if i % 4 == 0 else None),
            ).lastrowid
            for i in range(12)
        ]
        slices = []
        for _i in range(40):
            k = rnd.randint(1, 3)
            res = {
                "seconds": rnd.randint(600, 30000),
                "grams": [round(rnd.uniform(0, 120), 2) for _ in range(k)],
                "filament_types": [rnd.choice(["PLA", "petg", "ASA"]) for _ in range(k)],
                "filament_colours": [rnd.choice(["#FF0000", "#ffffffff", "#000000"]) for _ in range(k)],
            }
            slices.append(
                (
                    conn.execute(
                        "INSERT INTO slices(file_id, user_id, printer_id, model, status, result) "
                        "VALUES (?, 1, ?, 'm', 'done', ?)",
                        (rnd.choice(files), printers[0], json.dumps(res)),
                    ).lastrowid,
                    res,
                )
            )
        (config.DATA_DIR / "history").mkdir(parents=True, exist_ok=True)
        for _i in range(n):
            sid, res = rnd.choice(slices)
            status = rnd.choices(["done", "failed", "cancelled"], [8, 1, 1])[0]
            day = rnd.randint(0, 700)
            start = f"datetime('now', '-{day} days', '-{rnd.randint(0, 86000)} seconds')"
            jid = conn.execute(
                "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, started_at, finished_at, error) "
                f"VALUES (?, ?, 1, ?, ?, {start}, datetime({start}, '+{rnd.randint(-5, 40000)} seconds'), ?)",
                (
                    sid,
                    rnd.choice(printers),
                    f"Teil {rnd.randint(1, 30)}",
                    status,
                    json.dumps({"code": "x"}) if status == "failed" else None,
                ),
            ).lastrowid
            if rnd.random() < 0.8:
                for f, g in enumerate(res["grams"]):
                    gr = round(g * rnd.uniform(0.1, 1), 2)
                    conn.execute(
                        "INSERT INTO spool_usage(job_id, printer_id, spool_id, filament, material, color, grams, "
                        "cost) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            jid,
                            printers[0],
                            rnd.choice([None, 3]),
                            f,
                            rnd.choice([res["filament_types"][f], None]),
                            rnd.choice([res["filament_colours"][f], None]),
                            gr,
                            rnd.choice([round(gr * 0.025, 3), None]),
                        ),
                    )
            if rnd.random() < 0.2:
                conn.execute(
                    "INSERT INTO print_feedback(job_id, user_id, rating) VALUES (?, 1, ?)",
                    (jid, rnd.choice(["good", "bad"])),
                )
            if rnd.random() < 0.3:
                (config.DATA_DIR / "history" / f"{jid}.png").write_bytes(b"x")
        conn.commit()
    finally:
        conn.close()
    return printers


def test_stats_same_as_full_history_entries(client, admin, monkeypatch):
    """The statistics skip preview image, error and planned time per job. The numbers must stay exactly the same
    as when they were summed from the full history entries (the way before)."""
    from app import stats

    printers = _seed_many()
    client.put("/api/admin/settings", json={"price_per_kg": 23.5, "price_per_kwh": 0.317})
    cases = [{"days": 0}, {"days": 30}, {"days": 365}, {"days": 0, "printer_id": printers[1]}]
    new = [client.get("/api/stats", params=p).json() for p in cases]
    collect = stats._collect
    monkeypatch.setattr(stats, "_collect", lambda *a, **kw: collect(*a, **kw | {"full": True}))  # the way before
    old = [client.get("/api/stats", params=p).json() for p in cases]
    assert new == old
    assert new[0]["totals"]["prints"] > 300 and new[0]["estimated"] and len(new[0]["months"]) > 12
    assert new[0]["totals"]["energy_kwh"] > 0 and new[0]["totals"]["bad"] > 0

    # independent: summed here from the history entries (same order as the statistics)
    items, before = [], None
    while True:
        page = client.get("/api/history", params={"limit": 100, **({"before": before} if before else {})}).json()
        items += page["items"]
        if not page["more"]:
            break
        before = items[-1]["id"]
    t = new[0]["totals"]
    assert t["prints"] == len(items) and t["seconds"] == sum(i["seconds"] or 0 for i in items)
    g = c = k = 0.0
    for i in items:
        g, c, k = g + i["grams"], c + i["cost"], k + i["energy_kwh"]
    assert (t["grams"], t["cost"], t["energy_kwh"]) == (round(g, 2), round(c, 2), round(k, 3))
    assert t["energy_cost"] == round(k * 0.317, 2)
    for p in new[0]["printers"]:
        mine = [i for i in items if i["printer_id"] == p["printer_id"]]
        assert p["prints"] == len(mine) and p["done"] == sum(i["status"] == "done" for i in mine)
        assert p["power_w"] == mine[0]["power_w"]


def test_history_keeps_thumbnail_error_and_plan(client, admin):
    _seed_many(60)
    items = client.get("/api/history", params={"limit": 100}).json()["items"]
    assert any(i["thumbnail"] for i in items) and any(i["error"] for i in items)
    assert all("planned_seconds" in i and "thumbnail" in i and "error" in i for i in items)
