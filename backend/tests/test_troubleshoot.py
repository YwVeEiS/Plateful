"""'Print failed' help (feature 2): rules with context, limits, applying to the model and the profile, stats."""

import json
from pathlib import Path

import pytest

from app import config, db, troubleshoot
from app.engine import slicer
from app.printers.base import Adapter, empty_state
from app.printers.manager import manager

APP_RES = Path("/Applications/Snapmaker Orca.app/Contents/Resources")
needs_orca = pytest.mark.skipif(not (APP_RES / "profiles").is_dir(), reason="Orca-Profile fehlen")


def ctx(material="PLA", enclosed=False, extruder="direct", basic=None, values=None, geometry=None, **limits):
    mat = troubleshoot.MATERIAL.get(material, troubleshoot.MATERIAL["PLA"])
    v = {
        "nozzle_temperature": 220,
        "nozzle_temperature_initial_layer": 225,
        "bed_temperature": 60,
        "filament_retraction_length": 0.8,
        "filament_flow_ratio": 0.98,
        "initial_layer_speed": 50,
        "elefant_foot_compensation": 0.0,
        "support_top_z_distance": 0.2,
        "brim_width": 5,
        "seam_position": "aligned",
        "fan_max_speed": 80,
    }
    v.update(values or {})
    return {
        "material": material,
        "enclosed": enclosed,
        "extruder": extruder,
        "basic": {"quality": "standard", "supports": "off", "adhesion": "auto", "strength": "normal", **(basic or {})},
        "values": v,
        "geometry": geometry or {},
        "limits": {"nozzle_low": 190, "nozzle_high": 240, "bed_max": mat[4], **limits},
    }


def main(c, pid, detail=None):
    out = [s for s in troubleshoot.suggest(c, [{"id": pid, "detail": detail}]) if s["scope"] != "tip"]
    assert len(out) <= 1
    return out[0] if out else None


def tips(c, pid, detail=None):
    return [s["id"] for s in troubleshoot.suggest(c, [{"id": pid, "detail": detail}]) if s["scope"] == "tip"]


# --- rules ----------------------------------------------------------------------------------------------------


def test_every_problem_has_a_rule_and_at_most_two_tips():
    for pid in troubleshoot.PROBLEMS:
        out = troubleshoot.suggest(ctx(), [{"id": pid}])
        assert sum(s["scope"] == "tip" for s in out) <= 2
        assert sum(s["scope"] != "tip" for s in out) <= 1


def test_stringing_nozzle_down_then_retraction():
    s = main(ctx(), "stringing", "everywhere")
    assert s["scope"] == "material" and s["field"] == "nozzle_temperature"
    assert (s["before"], s["after"]) == (220, 210)
    assert s["change"]["advanced"] == {"nozzle_temperature": 210, "nozzle_temperature_initial_layer": 215}
    # at the lower limit of the profile: retraction instead
    s = main(ctx(values={"nozzle_temperature": 190}), "stringing")
    assert s["field"] == "filament_retraction_length" and s["after"] == 1.2
    # only partly down to the limit
    assert main(ctx(values={"nozzle_temperature": 195}), "stringing")["after"] == 190
    # between parts: retraction first
    assert main(ctx(), "stringing", "between")["field"] == "filament_retraction_length"
    assert "stringing.tip.dry" in tips(ctx(), "stringing")
    assert "stringing.tip.calibrate_retract" in tips(ctx(), "stringing")  # K1: the retraction test


def test_retraction_limits_per_extruder():
    c = ctx(values={"filament_retraction_length": 1.8})
    assert main(c, "stringing", "between")["after"] == 2.0  # direct: max 2 mm
    c = ctx(values={"filament_retraction_length": 2.0, "nozzle_temperature": 190})
    assert main(c, "stringing", "between") is None  # nothing left to change
    c = ctx(extruder="bowden", values={"filament_retraction_length": 5.0})
    assert main(c, "stringing", "between")["after"] == 5.4  # Bowden: up to 6 mm


def test_warping_abs_open_and_closed():
    s = main(ctx("ABS"), "warping")
    assert s["change"] == {"basic": {"adhesion": "on"}} and s["scope"] == "model"
    assert tips(ctx("ABS"), "warping")[0] == "warping.tip.enclosure"
    assert tips(ctx("ASA", enclosed=True), "warping")[0] == "warping.tip.chamber_preheat"
    # brim already on: wider
    s = main(ctx("ABS", basic={"adhesion": "on"}), "warping")
    assert s["field"] == "brim_width" and s["after"] == 8


def test_warping_pla_brim_then_bed():
    assert main(ctx(), "warping")["change"] == {"basic": {"adhesion": "on"}}
    s = main(ctx(basic={"adhesion": "on"}, values={"brim_width": 10}), "warping")
    assert s["field"] == "bed_temperature" and (s["before"], s["after"]) == (60, 65) and s["scope"] == "material"
    # bed at the PLA maximum: nothing
    assert main(ctx(basic={"adhesion": "on"}, values={"brim_width": 10, "bed_temperature": 70}), "warping") is None


def test_comes_loose_start_and_later():
    s = main(ctx(), "bed_adhesion", "start")
    assert s["field"] == "bed_temperature" and s["after"] == 65
    assert tips(ctx(), "bed_adhesion", "start") == ["bed_adhesion.tip.clean_plate", "bed_adhesion.tip.z_offset"]
    # bed at the limit: slower first layer (−20 %)
    s = main(ctx(values={"bed_temperature": 70}), "bed_adhesion", "start")
    assert s["field"] == "initial_layer_speed" and s["after"] == 40
    # later: brim, then supports when the model overhangs (smart detection)
    assert main(ctx(), "bed_adhesion", "later")["change"] == {"basic": {"adhesion": "on"}}
    c = ctx(basic={"adhesion": "on"}, values={"brim_width": 12}, geometry={"overhang": 120})
    assert main(c, "spaghetti")["change"] == {"basic": {"supports": "auto"}}
    c = ctx(basic={"adhesion": "on"}, values={"brim_width": 12})
    assert main(c, "spaghetti")["field"] == "bed_temperature"


def test_sagging_supports_or_fan():
    assert main(ctx(), "sagging")["change"] == {"basic": {"supports": "auto"}}
    s = main(ctx(basic={"supports": "auto"}), "sagging")
    assert s["field"] == "fan_max_speed" and s["after"] == 100
    assert main(ctx("ABS", basic={"supports": "auto"}), "sagging") is None  # no strong fan for ABS
    assert "sagging.tip.orient" in tips(ctx(), "sagging")


def test_flow_quality_seam_efc_supports():
    s = main(ctx(), "gaps")
    assert s["field"] == "filament_flow_ratio" and s["after"] == pytest.approx(1.01)
    assert "gaps.tip.calibrate_flow" in tips(ctx(), "gaps")
    assert main(ctx(basic={"quality": "fast"}), "gaps")["change"] == {"basic": {"quality": "standard"}}
    assert main(ctx(), "blobs")["after"] == pytest.approx(0.95)
    assert main(ctx(values={"filament_flow_ratio": 0.51}), "blobs")["after"] == 0.5  # profile minimum
    assert main(ctx(), "zits")["change"] == {"advanced": {"seam_position": "back"}}
    assert main(ctx(values={"seam_position": "back"}), "zits")["field"] == "filament_flow_ratio"
    s = main(ctx(), "elephant_foot")
    assert s["field"] == "elefant_foot_compensation" and s["after"] == 0.15
    s = main(ctx(values={"elefant_foot_compensation": 0.15}), "elephant_foot")
    assert s["field"] == "bed_temperature" and s["after"] == 55
    s = main(ctx(), "supports_hard")
    assert s["field"] == "support_top_z_distance" and s["after"] == 0.25
    assert main(ctx(), "layer_shift") is None and tips(ctx(), "layer_shift") == [
        "layer_shift.tip.belts",
        "layer_shift.tip.collision",
    ]


def test_two_problems_same_value_first_wins():
    out = troubleshoot.suggest(ctx(), [{"id": "gaps"}, {"id": "blobs"}])
    mains = [s for s in out if s["scope"] != "tip"]
    assert [s["id"] for s in mains] == ["gaps.flow"]
    out = troubleshoot.suggest(ctx(), [{"id": "warping"}, {"id": "stringing"}])
    assert [s["field"] for s in out if s["scope"] != "tip"] == ["adhesion", "nozzle_temperature"]


def test_material_and_enclosure():
    assert troubleshoot.material_of("PETG-CF") == "PETG" and troubleshoot.material_of("asa") == "ASA"
    assert troubleshoot.material_of("PET-CF") == "PET-CF"
    assert troubleshoot.enclosed("bambu_p1s") and troubleshoot.enclosed("bambu_x1c")
    assert not troubleshoot.enclosed("snapmaker_u1")


# --- API ------------------------------------------------------------------------------------------------------


def _seed(status="failed", params=None, result=None, model="snapmaker_u1", started="2026-12-01T10:00:00Z"):
    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('U1', ?, 'moonraker', 'x')", (model,)
        ).lastrowid
        fid = conn.execute(
            "INSERT INTO files(user_id, name, ext, size, sha256) VALUES (1, 'Clip.stl', '.stl', 1, 'x')"
        ).lastrowid
        res = result or {"grams": [12.0], "seconds": 3600, "filament_types": ["PLA"]}
        p = params or {
            "mapping": [0],
            "basic": {"quality": "standard", "supports": "off", "adhesion": "auto", "strength": "normal"},
            "plate_type": "textured",
        }
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, status, result, params) "
            "VALUES (?, 1, ?, ?, 'done', ?, ?)",
            (fid, pid, model, json.dumps(res), json.dumps(p)),
        ).lastrowid
        jid = conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, started_at, finished_at) "
            "VALUES (?, ?, 1, 'Clip', ?, ?, '2026-12-01T11:00:00Z')",
            (sid, pid, status, started),
        ).lastrowid
        conn.commit()
        return pid, fid, sid, jid
    finally:
        conn.close()


def _job(sid, pid, status, started):
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, started_at, finished_at) "
            "VALUES (?, ?, 1, 'Clip', ?, ?, ?)",
            (sid, pid, status, started, started),
        )
        conn.commit()
    finally:
        conn.close()


def test_feedback_and_next_print(client, admin, monkeypatch):
    monkeypatch.setattr(config, "ORCA_PROFILES", "/nonexistent")  # without profiles: typical values
    monkeypatch.setattr("app.engine.library._library", None)
    pid, fid, sid, jid = _seed()
    assert client.get(f"/api/jobs/{jid}/feedback").json() == {"feedback": None, "learn": None}
    r = client.post(
        f"/api/jobs/{jid}/feedback",
        json={
            "rating": "bad",
            "problems": [{"id": "warping"}, {"id": "stringing", "detail": "everywhere"}, {"id": "warping"}],
        },
    )
    assert r.status_code == 200, r.text
    fb = r.json()["feedback"]
    assert [p["id"] for p in fb["problems"]] == ["warping", "stringing"]
    mains = [s for s in fb["suggestions"] if s["scope"] != "tip"]
    assert [s["id"] for s in mains] == ["warping.brim", "stringing.nozzle"]
    assert mains[1]["before"] == 215 and mains[1]["after"] == 205  # PLA without profile: 215 °C
    assert fb["context"]["material"] == "PLA" and fb["profile_offer"] is None  # printer not connected
    assert (
        client.post(f"/api/jobs/{jid}/feedback", json={"rating": "bad", "problems": [{"id": "x"}]}).status_code == 400
    )
    assert (
        client.post(f"/api/jobs/{jid}/feedback/apply", json={"suggestions": ["warping.tip.clean_plate"]}).status_code
        == 400
    )
    # take both: they apply to the next print of the model
    r = client.post(f"/api/jobs/{jid}/feedback/apply", json={"suggestions": ["warping.brim", "stringing.nozzle"]})
    assert r.status_code == 200, r.text
    nxt = client.get(f"/api/files/{fid}/prefs").json()["next"]
    assert nxt["basic"] == {"adhesion": "on"}
    assert nxt["advanced"] == {"nozzle_temperature": 205, "nozzle_temperature_initial_layer": 205}
    assert nxt["source"].startswith("feedback:") and len(nxt["items"]) == 2
    assert client.get(f"/api/jobs/{jid}/feedback").json()["feedback"]["applied"] == ["warping.brim", "stringing.nozzle"]
    # to the profile only with a material topic and a connected printer
    assert (
        client.post(
            f"/api/jobs/{jid}/feedback/apply", json={"suggestions": ["warping.brim"], "to_profile": True}
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/jobs/{jid}/feedback/apply", json={"suggestions": ["stringing.nozzle"], "to_profile": True}
        ).status_code
        == 409
    )
    # undo
    assert client.delete(f"/api/files/{fid}/prefs/next").status_code == 200
    assert client.get(f"/api/files/{fid}/prefs").json()["next"] is None
    # apply again, then a print of the model finishes: used up
    client.post(f"/api/jobs/{jid}/feedback/apply", json={"suggestions": ["warping.brim"]})
    _job(sid, pid, "failed", "2099-01-01T10:00:00Z")
    assert client.get(f"/api/files/{fid}/prefs").json()["next"]["basic"] == {"adhesion": "on"}
    _job(sid, pid, "done", "2099-01-02T10:00:00Z")
    assert client.get(f"/api/files/{fid}/prefs").json()["next"] is None


def test_feedback_rules_use_the_print(client, admin, monkeypatch):
    monkeypatch.setattr(config, "ORCA_PROFILES", "/nonexistent")
    monkeypatch.setattr("app.engine.library._library", None)
    params = {
        "mapping": [2, 0],
        "plate_type": "smooth",
        "advanced": {"bed_temperature": 105},
        "basic": {"quality": "fast", "supports": "auto", "adhesion": "on", "strength": "normal"},
    }
    res = {"grams": [1.0, 30.0], "filament_types": ["PLA", "ABS"]}
    pid, fid, sid, jid = _seed("done", params, res, model="bambu_p1s")
    fb = client.post(
        f"/api/jobs/{jid}/feedback",
        json={
            "rating": "bad",
            "problems": [{"id": "warping"}, {"id": "gaps"}, {"id": "bed_adhesion", "detail": "start"}],
        },
    ).json()["feedback"]
    assert fb["context"] == {
        "material": "ABS",
        "enclosed": True,
        "extruder": "direct",
        "printer_id": pid,
        "tool": 0,
        "file_id": fid,
    }
    by = {s["id"]: s for s in fb["suggestions"]}
    assert by["warping.brim_wider"]["after"] == 8 and "warping.tip.chamber_preheat" in by
    assert by["gaps.quality"]["after"] == "standard"
    assert by["bed_adhesion.bed"]["before"] == 105 and by["bed_adhesion.bed"]["after"] == 110


def test_learning_model_on_the_rating_card(client, admin):
    pid, fid, sid, jid = _seed(status="done")
    conn = db.connect()
    try:
        conn.execute("UPDATE files SET name = 'OrcaToleranceTest.stl' WHERE id = ?", (fid,))
        conn.commit()
    finally:
        conn.close()
    assert client.get(f"/api/jobs/{jid}/feedback").json()["learn"] == {
        "id": "tolerance",
        "title": "Orca Tolerance Test",
        "next": "/more/calibrate",
    }


def test_job_must_have_ended(client, admin):
    pid, fid, sid, jid = _seed("printing")
    assert client.post(f"/api/jobs/{jid}/feedback", json={"rating": "good"}).status_code == 409
    assert client.post("/api/jobs/999/feedback", json={"rating": "good"}).status_code == 404


def test_stats_count_bad_prints(client, admin):
    pid, fid, sid, jid = _seed("done")
    _job(sid, pid, "done", "2026-12-02T10:00:00Z")
    _job(sid, pid, "failed", "2026-12-03T10:00:00Z")
    s = client.get("/api/stats", params={"days": 0}).json()
    assert s["totals"]["success_rate"] == 0.667 and s["totals"]["bad"] == 0
    assert (
        client.post(f"/api/jobs/{jid}/feedback", json={"rating": "bad", "problems": [{"id": "zits"}]}).status_code
        == 200
    )
    s = client.get("/api/stats", params={"days": 0}).json()
    assert s["totals"]["bad"] == 1 and s["totals"]["success_rate"] == 0.333
    assert s["printers"][0]["bad"] == 1 and s["printers"][0]["success_rate"] == 0.333
    items = {i["id"]: i for i in client.get("/api/history").json()["items"]}
    assert items[jid]["rating"] == "bad"
    # rated again as good: the latest counts
    client.post(f"/api/jobs/{jid}/feedback", json={"rating": "good", "problems": [{"id": "zits"}]})
    assert client.get("/api/stats", params={"days": 0}).json()["totals"]["success_rate"] == 0.667
    assert client.get(f"/api/jobs/{jid}/feedback").json()["feedback"]["problems"] == []


# --- with Orca profiles: values from the profile, the slot's own profile --------------------------------------

TOOLS = [
    {"index": 0, "label": "1", "type": "PLA", "color": "#FFFFFF", "empty": False},
    {"index": 1, "label": "2", "type": "PETG", "color": "#00FF00", "empty": False},
]


class FakeU1(Adapter):
    protocol = "moonraker"

    def __init__(self, row):
        super().__init__(row, self._noop)
        self.sent = []
        self.reported_tools = [dict(t) for t in TOOLS]
        self.state = {**empty_state(), "status": "idle", "tools": [dict(t) for t in TOOLS]}

    async def _noop(self, pid):
        return None

    async def set_filament(self, index, entry, info):
        self.sent.append(index)


@needs_orca
def test_profile_values_and_apply_to_profile(client, admin, monkeypatch):
    monkeypatch.setattr(config, "ORCA_PROFILES", str(APP_RES / "profiles"))
    monkeypatch.setattr("app.engine.library._library", None)
    from app import printing

    name = printing.filament_profiles("snapmaker_u1", TOOLS, [0], [{}])[0]
    params = {
        "mapping": [0],
        "filaments": [name],
        "plate_type": "textured",
        "basic": {"quality": "standard", "supports": "off", "adhesion": "auto", "strength": "normal"},
    }
    pid, fid, sid, jid = _seed("failed", params)
    row = {"id": pid, "name": "U1", "model": "snapmaker_u1", "protocol": "moonraker", "host": "x", "settings": {}}
    manager.rows[pid] = row
    manager.adapters[pid] = FakeU1(row)
    try:
        flat = slicer.library().flat("filament", name)
        temp = int(
            float(
                str(
                    flat["nozzle_temperature"][0]
                    if isinstance(flat["nozzle_temperature"], list)
                    else flat["nozzle_temperature"]
                )
            )
        )
        fb = client.post(
            f"/api/jobs/{jid}/feedback",
            json={"rating": "bad", "problems": [{"id": "stringing", "detail": "everywhere"}]},
        ).json()["feedback"]
        s = next(x for x in fb["suggestions"] if x["scope"] == "material")
        assert s["before"] == temp
        assert fb["profile_offer"]["slot"] == "T1" and not fb["profile_offer"]["own"]
        r = client.post(f"/api/jobs/{jid}/feedback/apply", json={"suggestions": [s["id"]], "to_profile": True})
        assert r.status_code == 200, r.text
        prof = r.json()["profile"]
        assert prof["created"] and prof["name"].endswith("· angepasst (U1 T1)")
        assert prof["new"]["nozzle_temperature"] == s["after"]
        assert manager.adapters[pid].sent == []  # nothing to the printer
        # the slot uses it now; a second change updates the same profile
        fb = client.post(f"/api/jobs/{jid}/feedback", json={"rating": "bad", "problems": [{"id": "blobs"}]}).json()[
            "feedback"
        ]
        assert fb["profile_offer"]["own"]
        s2 = next(x for x in fb["suggestions"] if x["scope"] == "material")
        prof2 = client.post(
            f"/api/jobs/{jid}/feedback/apply", json={"suggestions": [s2["id"]], "to_profile": True}
        ).json()["profile"]
        assert prof2["profile_id"] == prof["profile_id"] and not prof2["created"]
        # the slot holds another material now: no offer
        manager.adapters[pid].state["tools"][0]["type"] = "PETG"
        fb = client.post(f"/api/jobs/{jid}/feedback", json={"rating": "bad", "problems": [{"id": "blobs"}]}).json()[
            "feedback"
        ]
        assert fb["profile_offer"] is None
    finally:
        manager.adapters.clear()
        manager.rows.clear()
