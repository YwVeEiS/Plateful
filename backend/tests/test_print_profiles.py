from app import db
from tests.test_library import _upload
from tests.test_machines import lib, needs_profiles  # noqa: F401


def _printer(model="bambu_p1s", protocol="bambu"):
    conn = db.connect()
    try:
        pid = conn.execute("INSERT INTO printers(name, model, protocol, host) VALUES ('P', ?, ?, 'x')",
                           (model, protocol)).lastrowid
        conn.commit()
        return pid
    finally:
        conn.close()


@needs_profiles
def test_system_profiles(client, admin, lib):  # noqa: F811
    pid = _printer()
    r = client.get(f"/api/printers/{pid}/system-profiles")
    assert r.status_code == 200, r.text
    d = r.json()
    names = [p["name"] for p in d["processes"]]
    assert "0.20mm Standard @BBL X1C" in names
    heights = [float(p["layer_height"]) for p in d["processes"]]
    assert heights == sorted(heights)
    assert any(f["name"].startswith("Bambu PLA Basic") for f in d["filaments"])
    a = client.get(f"/api/advanced?printer_id={pid}&process_name=0.12mm%20Fine%20@BBL%20X1C")
    assert a.status_code == 200, a.text
    assert str(a.json()["defaults"].get("layer_height")).startswith("0.12")


@needs_profiles
def test_generic_printer_gets_universal_filaments(client, admin, lib):  # noqa: F811
    pid = _printer("orca:Voron 2.4 350 0.4 nozzle", "moonraker")
    d = client.get(f"/api/printers/{pid}/system-profiles").json()
    assert d["processes"] and any(f["type"] == "PLA" for f in d["filaments"])


@needs_profiles
def test_slice_rejects_foreign_profile(client, admin, lib):  # noqa: F811
    pid = _printer()
    f = _upload(client, "cube.stl")
    r = client.post("/api/slices", json={"file_id": f["id"], "printer_id": pid,
                                         "process_name": "0.20mm Standard @Snapmaker U1 (0.4 nozzle)"})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "profile_unknown"
    r = client.post("/api/slices", json={"file_id": f["id"], "printer_id": pid, "filament_names": ["Nope"]})
    assert r.status_code == 400
