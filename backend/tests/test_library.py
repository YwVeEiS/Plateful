"""Library: list with search/sorting, last printed, rename, delete."""

import struct

from app import config, db


def _stl(size=10.0) -> bytes:
    # tetrahedron as a binary STL
    p = [(0, 0, 0), (size, 0, 0), (0, size, 0), (0, 0, size)]
    faces = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]
    out = b"\0" * 80 + struct.pack("<I", len(faces))
    for f in faces:
        out += struct.pack("<3f", 0, 0, 0)
        for i in f:
            out += struct.pack("<3f", *p[i])
        out += b"\0\0"
    return out


def _upload(client, name, size=10.0):
    r = client.post("/api/files", files={"file": (name, _stl(size), "model/stl")})
    assert r.status_code == 200, r.text
    return r.json()


def _slice_and_job(file_id, status):
    conn = db.connect()
    try:
        conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES ('U1', 'snapmaker_u1', 'moonraker', 'x')"
        )
        pid = conn.execute("SELECT MAX(id) FROM printers").fetchone()[0]
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, status) VALUES (?, 1, ?, 'snapmaker_u1', 'done')",
            (file_id, pid),
        ).lastrowid
        conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, started_at) "
            "VALUES (?, ?, 1, 'x', ?, '2030-01-01T00:00:00Z')",
            (sid, pid, status),
        )
        return sid
    finally:
        conn.close()


def test_list_search_sort(client, admin):
    a = _upload(client, "Becher.stl")
    b = _upload(client, "Haken_100%.stl", 12)
    c = _upload(client, "Zahnrad.stl", 14)

    def names(**q):
        return [f["name"] for f in client.get("/api/files", params=q).json()["files"]]

    assert names(sort="added") == ["Zahnrad.stl", "Haken_100%.stl", "Becher.stl"]
    assert names(sort="name") == ["Becher.stl", "Haken_100%.stl", "Zahnrad.stl"]
    assert names(q="haken") == ["Haken_100%.stl"]
    assert names(q="100%") == ["Haken_100%.stl"]
    assert names(q="_") == ["Haken_100%.stl"]  # _ is not a wildcard
    sid = _slice_and_job(a["id"], "done")
    files = client.get("/api/files").json()["files"]
    assert files[0]["name"] == "Becher.stl"  # last printed first
    assert files[0]["prints"] == 1 and files[0]["last_printed"] and files[0]["again_slice"] == sid
    assert names(sort="printed")[0] == "Becher.stl"
    assert c["id"] and b["id"]


def test_rename_keeps_extension(client, admin):
    f = _upload(client, "alt.stl")
    r = client.patch(f"/api/files/{f['id']}", json={"name": "  Neuer Name  "})
    assert r.status_code == 200 and r.json()["name"] == "Neuer Name.stl"
    assert client.patch(f"/api/files/{f['id']}", json={"name": "x.STL"}).json()["name"] == "x.stl"
    assert client.patch(f"/api/files/{f['id']}", json={"name": "a/b"}).json()["name"] == "a-b.stl"
    assert client.patch(f"/api/files/{f['id']}", json={"name": ".stl"}).status_code == 400


def test_delete_keeps_history(client, admin):
    f = _upload(client, "weg.stl")
    sid = _slice_and_job(f["id"], "printing")
    assert client.delete(f"/api/files/{f['id']}").status_code == 409  # printing right now
    conn = db.connect()
    conn.execute("UPDATE jobs SET status = 'done'")
    conn.close()
    (config.SLICES_DIR / str(sid)).mkdir(parents=True)
    assert client.delete(f"/api/files/{f['id']}").status_code == 200
    assert not (config.FILES_DIR / str(f["id"])).exists()
    assert not (config.SLICES_DIR / str(sid)).exists()
    assert client.get(f"/api/files/{f['id']}").status_code == 404
    assert client.get("/api/files").json()["files"] == []
    # history stays
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
    conn.close()
    # uploading the same file again creates a new entry
    g = _upload(client, "weg.stl")
    assert g["id"] != f["id"]


def _printed(file_id, status="done", printer="U1", types=("PLA",), params=None, output=None):
    """A slice with a result and a job that ran on the printer `printer`."""
    import json

    conn = db.connect()
    try:
        pid = conn.execute(
            "INSERT INTO printers(name, model, protocol, host) VALUES (?, 'snapmaker_u1', 'moonraker', 'x')", (printer,)
        ).lastrowid
        result = {
            "filament_types": list(types),
            "filament_colours": ["#FF0000"] * len(types),
            "grams": [12.5] * len(types),
            "seconds": 3600,
        }
        if output:
            result["output"] = output
        sid = conn.execute(
            "INSERT INTO slices(file_id, user_id, printer_id, model, status, params, result) "
            "VALUES (?, 1, ?, 'snapmaker_u1', 'done', ?, ?)",
            (file_id, pid, json.dumps(params or {}), json.dumps(result)),
        ).lastrowid
        jid = conn.execute(
            "INSERT INTO jobs(slice_id, printer_id, user_id, name, status, started_at, finished_at) "
            "VALUES (?, ?, 1, 'x', ?, '2030-01-01T00:00:00Z', '2030-01-01T01:00:00Z')",
            (sid, pid, status),
        ).lastrowid
        return sid, jid
    finally:
        conn.close()


def test_favorite_and_filters(client, admin):
    a = _upload(client, "Becher.stl")
    b = _upload(client, "Haken.stl", 12)
    c = _upload(client, "Zahnrad.stl", 14)
    assert a["favorite"] is False
    r = client.patch(f"/api/files/{b['id']}", json={"favorite": True})
    assert r.status_code == 200 and r.json()["favorite"] is True and r.json()["name"] == "Haken.stl"
    _printed(a["id"])
    _printed(c["id"], status="cancelled")  # cancelled before it ran: not printed

    def names(**q):
        return sorted(f["name"] for f in client.get("/api/files", params=q).json()["files"])

    assert names(filter="all") == ["Becher.stl", "Haken.stl", "Zahnrad.stl"]
    assert names(filter="favorites") == ["Haken.stl"]
    assert names(filter="printed") == ["Becher.stl"]
    assert names(filter="never") == ["Haken.stl", "Zahnrad.stl"]
    assert client.get("/api/files", params={"filter": "x"}).status_code == 422
    assert client.patch(f"/api/files/{b['id']}", json={"favorite": False}).json()["favorite"] is False
    assert names(filter="favorites") == []
    # renaming still works and leaves the star alone
    client.patch(f"/api/files/{a['id']}", json={"favorite": True})
    r = client.patch(f"/api/files/{a['id']}", json={"name": "Tasse"})
    assert r.json()["name"] == "Tasse.stl" and r.json()["favorite"] is True


def test_search_material_and_printer(client, admin):
    a = _upload(client, "Becher.stl")
    b = _upload(client, "Haken.stl", 12)
    _upload(client, "Zahnrad.stl", 14)
    _printed(a["id"], printer="Werkstatt", types=("PETG", "TPU"))
    _printed(b["id"], printer="Keller", types=("PLA",))

    def names(q, **kw):
        return sorted(f["name"] for f in client.get("/api/files", params={"q": q, **kw}).json()["files"])

    assert names("tpu") == ["Becher.stl"]
    assert names("PLA") == ["Haken.stl"]
    assert names("keller") == ["Haken.stl"]
    assert names("zahn") == ["Zahnrad.stl"]
    assert names("stl") == ["Becher.stl", "Haken.stl", "Zahnrad.stl"]
    assert names("PLA", filter="never") == []


def test_prints_history(client, admin):
    f = _upload(client, "Becher.stl")
    params = {
        "basic": {"quality": "fine", "supports": "auto", "adhesion": "on", "strength": "normal"},
        "plate_type": "textured",
        "advanced": {"wall_loops": "4"},
        "mapping": [0],
    }
    sid1, j1 = _printed(f["id"], params=params, output="plate_1.gcode")
    sid2, j2 = _printed(f["id"], status="failed", types=("PETG",))
    (config.SLICES_DIR / str(sid1)).mkdir(parents=True)
    (config.SLICES_DIR / str(sid1) / "plate_1.gcode").write_text(";")
    r = client.get(f"/api/files/{f['id']}/prints")
    assert r.status_code == 200
    items = r.json()["items"]
    assert [it["id"] for it in items] == [j2, j1]
    old = items[1]
    assert old["status"] == "done" and old["printer"] == "U1" and old["seconds"] == 3600
    assert old["grams"] == 12.5 and old["filaments"][0]["material"] == "PLA"
    assert old["settings"]["quality"] == "fine" and old["settings"]["supports"] == "auto"
    assert old["settings"]["adhesion"] == "on" and old["settings"]["advanced"] == 1
    assert old["slice_ready"] is True and old["slice_id"] == sid1
    assert items[0]["status"] == "failed" and items[0]["slice_ready"] is False
    # slice folder cleaned up: the history and its settings stay, only "exactly the same" is gone
    import shutil

    shutil.rmtree(config.SLICES_DIR / str(sid1))
    items = client.get(f"/api/files/{f['id']}/prints").json()["items"]
    assert items[1]["settings"]["quality"] == "fine" and items[1]["slice_ready"] is False
    assert client.get("/api/files/9999/prints").status_code == 404
