"""Bibliothek: Liste mit Suche/Sortierung, zuletzt gedruckt, Umbenennen, Löschen."""
import struct

from app import config, db


def _stl(size=10.0) -> bytes:
    # Tetraeder als Binär-STL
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
        conn.execute("INSERT INTO printers(name, model, protocol, host) VALUES ('U1', 'snapmaker_u1', 'moonraker', 'x')")
        pid = conn.execute("SELECT MAX(id) FROM printers").fetchone()[0]
        sid = conn.execute("INSERT INTO slices(file_id, user_id, printer_id, model, status) "
                           "VALUES (?, 1, ?, 'snapmaker_u1', 'done')", (file_id, pid)).lastrowid
        conn.execute("INSERT INTO jobs(slice_id, printer_id, user_id, name, status, started_at) "
                     "VALUES (?, ?, 1, 'x', ?, '2030-01-01T00:00:00Z')", (sid, pid, status))
        return sid
    finally:
        conn.close()


def test_list_search_sort(client, admin):
    a = _upload(client, "Becher.stl")
    b = _upload(client, "Haken_100%.stl", 12)
    c = _upload(client, "Zahnrad.stl", 14)
    names = lambda **q: [f["name"] for f in client.get("/api/files", params=q).json()["files"]]
    assert names(sort="added") == ["Zahnrad.stl", "Haken_100%.stl", "Becher.stl"]
    assert names(sort="name") == ["Becher.stl", "Haken_100%.stl", "Zahnrad.stl"]
    assert names(q="haken") == ["Haken_100%.stl"]
    assert names(q="100%") == ["Haken_100%.stl"]
    assert names(q="_") == ["Haken_100%.stl"]  # _ ist kein Platzhalter
    sid = _slice_and_job(a["id"], "done")
    files = client.get("/api/files").json()["files"]
    assert files[0]["name"] == "Becher.stl"  # zuletzt gedruckt zuerst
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
    assert client.delete(f"/api/files/{f['id']}").status_code == 409  # druckt gerade
    conn = db.connect()
    conn.execute("UPDATE jobs SET status = 'done'")
    conn.close()
    (config.SLICES_DIR / str(sid)).mkdir(parents=True)
    assert client.delete(f"/api/files/{f['id']}").status_code == 200
    assert not (config.FILES_DIR / str(f["id"])).exists()
    assert not (config.SLICES_DIR / str(sid)).exists()
    assert client.get(f"/api/files/{f['id']}").status_code == 404
    assert client.get("/api/files").json()["files"] == []
    # Verlauf bleibt
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
    conn.close()
    # dieselbe Datei neu hochladen legt einen neuen Eintrag an
    g = _upload(client, "weg.stl")
    assert g["id"] != f["id"]
