"""Streaming upload (body straight into the target file, SHA-256 on the way) and packed STL downloads."""

import asyncio
import gzip
import hashlib
import io
import os
import random
import struct
import zipfile

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app import config, db, printing, store

from .test_library import _stl, _upload
from .test_samples import write_3mf

BOUNDARY = "----platefultest"


def _big_stl(triangles: int, seed: int = 1) -> bytes:
    """Binary STL with many different triangles (does not pack well, like a scanned/sculpted model)."""
    rnd = random.Random(seed)
    out = io.BytesIO()
    out.write(b"\0" * 80 + struct.pack("<I", triangles))
    for _ in range(triangles):
        out.write(struct.pack("<12f", *(rnd.uniform(0, 50) for _ in range(12))) + b"\0\0")
    return out.getvalue()


def _body(name: str, data: bytes, extra_field: bool = False) -> bytes:
    head = b""
    if extra_field:  # a plain form field before the file must be skipped
        head = (f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="note"\r\n\r\nhallo\r\n').encode()
    return (
        head
        + f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n".encode()
        + data
        + f"\r\n--{BOUNDARY}--\r\n".encode()
    )


def _post(client, body, path="/api/files", **headers):
    return client.post(
        path, content=body, headers={"Content-Type": f"multipart/form-data; boundary={BOUNDARY}", **headers}
    )


def _leftovers():
    d = config.FILES_DIR
    return [p.name for p in d.iterdir() if p.name.startswith(".upload-")] if d.exists() else []


def _row(fid):
    conn = db.connect()
    try:
        return conn.execute("SELECT sha256, size FROM files WHERE id = ?", (fid,)).fetchone()
    finally:
        conn.close()


def test_large_upload_streams_and_hashes(client, admin, monkeypatch):
    data = _big_stl(150_000)  # ~7.5 MB: several flushes of 1 MB
    flushes = []
    real = printing.files._write_hash

    def spy(out, h, parts):
        with pytest.raises(RuntimeError):  # writing and hashing run in a worker thread, not in the event loop
            asyncio.get_running_loop()
        flushes.append(sum(len(p) for p in parts))
        real(out, h, parts)

    monkeypatch.setattr(printing.files, "_write_hash", spy)
    hashed = []
    monkeypatch.setattr(store, "_sha256", lambda p: hashed.append(p))  # no second pass over the file
    r = client.post("/api/files", files={"file": ("Groß.stl", data, "model/stl")})
    assert r.status_code == 200, r.text
    f = r.json()
    assert f["name"] == "Groß.stl" and f["size"] == len(data)
    assert len(flushes) >= 2 and sum(flushes) == len(data)
    assert hashed == []
    row = _row(f["id"])
    assert row["sha256"] == hashlib.sha256(data).hexdigest() and row["size"] == len(data)
    assert (config.FILES_DIR / str(f["id"]) / "model.stl").read_bytes() == data
    assert _leftovers() == []


def test_extra_fields_and_duplicate(client, admin):
    data = _stl(33.0)
    a = _post(client, _body("Dup.stl", data, extra_field=True))
    assert a.status_code == 200, a.text
    b = _post(client, _body("Dup.stl", data))
    assert b.status_code == 200 and b.json()["id"] == a.json()["id"]  # same hash and name: same file
    c = _post(client, _body("Anders.stl", data))
    assert c.json()["id"] != a.json()["id"]
    assert _leftovers() == []


def test_limit(client, admin, monkeypatch):
    monkeypatch.setattr(config, "MAX_UPLOAD_MB", 1)
    data = _big_stl(60_000)  # ~3 MB
    # announced too big: refused before the body is read
    r = _post(client, _body("big.stl", data))
    assert r.status_code == 413 and r.json()["detail"] == {"code": "file_too_big", "max_mb": 1}
    # without Content-Length (chunked): refused once the limit is passed
    body = _body("big.stl", data)
    r = _post(client, (body[i : i + 65536] for i in range(0, len(body), 65536)))
    assert r.status_code == 413 and r.json()["detail"]["code"] == "file_too_big"
    # just below the limit still goes
    ok = _post(client, _body("ok.stl", _big_stl(20_000)))
    assert ok.status_code == 200, ok.text
    assert _leftovers() == []
    assert list((config.FILES_DIR).glob("*/model.stl")) == [config.FILES_DIR / str(ok.json()["id"]) / "model.stl"]


def test_wrong_type_missing_file_broken_body(client, admin):
    assert _post(client, _body("x.exe", b"MZ" * 1000)).json()["detail"]["code"] == "file_type"
    r = client.post("/api/files", data={"note": "nur Text"}, files={"other": ("a.stl", _stl(), "model/stl")})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "no_file"
    r = client.post("/api/files", content=b"abc", headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 422
    # body ends in the middle of the file (connection cut, nothing more comes)
    cut = _body("cut.stl", _stl(20.0))[:-40]
    r = _post(client, cut)
    assert r.status_code == 400 and r.json()["detail"]["code"] == "upload_aborted"
    assert _leftovers() == []
    conn = db.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
    finally:
        conn.close()


def _request(messages):
    it = iter(messages)

    async def receive():
        return next(it)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/files",
        "query_string": b"",
        "headers": [(b"content-type", f"multipart/form-data; boundary={BOUNDARY}".encode())],
    }
    return Request(scope, receive)


def test_client_disconnect(tmp_path):
    body = _body("a.stl", os.urandom(3 * 1024 * 1024))
    msgs = [
        {"type": "http.request", "body": body[i : i + 300_000], "more_body": True} for i in range(0, 2_000_000, 300_000)
    ]
    msgs.append({"type": "http.disconnect"})
    dest = tmp_path / "part"
    with pytest.raises(HTTPException) as e:
        asyncio.run(printing.receive_upload(_request(msgs), dest, "x.stl", lambda n: None))
    assert e.value.status_code == 400 and e.value.detail["code"] == "upload_aborted"


def test_small_messages(tmp_path):
    """Many tiny network chunks, boundary split across them, name with umlauts."""
    data = os.urandom(2 * 1024 * 1024 + 123)
    body = _body("Würfel.3mf", data)
    msgs = [{"type": "http.request", "body": body[i : i + 997], "more_body": True} for i in range(0, len(body), 997)]
    msgs.append({"type": "http.request", "body": b"", "more_body": False})
    dest = tmp_path / "part"
    name, (digest, size) = asyncio.run(printing.receive_upload(_request(msgs), dest, "x.stl", lambda n: None))
    assert name == "Würfel.3mf" and size == len(data) and digest == hashlib.sha256(data).hexdigest()
    assert dest.read_bytes() == data


def test_import_upload_streams(client, admin, tmp_path):
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("teil.stl", _stl(12.0))
    r = _post(client, _body("thing.zip", z.getvalue()), path="/api/import/upload")
    assert r.status_code == 200, r.text
    assert r.json()["file"]["name"] == "teil.stl"
    assert _post(client, _body("x.stl", _stl()), path="/api/import/upload").status_code == 400
    # a 3MF sent as .zip keeps the hash computed while receiving
    write_3mf(tmp_path / "p.3mf")
    data = (tmp_path / "p.3mf").read_bytes()
    r = _post(client, _body("projekt.zip", data), path="/api/import/upload")
    assert r.status_code == 200, r.text
    assert r.json()["file"]["name"] == "projekt.3mf"
    assert _row(r.json()["file"]["id"])["sha256"] == hashlib.sha256(data).hexdigest()


# --- packed STL downloads ----------------------------------------------------------------


def test_stl_served_packed(client, admin):
    f = _upload(client, "Pack.stl", 25.0)
    model = config.FILES_DIR / str(f["id"]) / "model.stl"
    gz = store._pack_stl(model)  # what the background task does after the upload
    assert gz and gz.name == "model.stl.gz" and gzip.decompress(gz.read_bytes()) == model.read_bytes()
    r = client.get(f"/api/files/{f['id']}/model", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers["content-encoding"] == "gzip" and r.headers["content-type"] == "model/stl"
    assert "Accept-Encoding" in r.headers["vary"]
    assert r.content == model.read_bytes()  # httpx unpacks
    raw = client.get(f"/api/files/{f['id']}/model", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in raw.headers and raw.content == model.read_bytes()
    assert int(raw.headers["content-length"]) == model.stat().st_size


def test_stl_not_worth_packing(client, admin):
    data = _big_stl(2000)
    noise = bytearray(data)
    noise[84:] = os.urandom(len(data) - 84)  # random floats: gzip saves next to nothing
    r = client.post("/api/files", files={"file": ("Rauschen.stl", bytes(noise), "model/stl")})
    if r.status_code != 200:  # analysis may refuse NaN coordinates; the packing rule is what matters here
        pytest.skip(r.text)
    model = config.FILES_DIR / str(r.json()["id"]) / "model.stl"
    assert store._pack_stl(model) is None
    assert (model.parent / "model.stl.nogz").exists() and not (model.parent / "model.stl.gz").exists()
    assert store._pack_stl(model) is None  # not tried again
    g = client.get(f"/api/files/{r.json()['id']}/model", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in g.headers


def test_first_request_packs_in_background(client, admin):
    f = _upload(client, "Spaeter.stl", 30.0)
    model = config.FILES_DIR / str(f["id"]) / "model.stl"
    gz = model.with_name("model.stl.gz")
    gz.unlink(missing_ok=True)  # e.g. a file from before this change
    r = client.get(f"/api/files/{f['id']}/model", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.content == model.read_bytes()
    for _ in range(100):  # packing runs in a worker thread
        if gz.exists():
            break
        asyncio.run(asyncio.sleep(0.02))
    assert gz.exists()
    r = client.get(f"/api/files/{f['id']}/model", headers={"Accept-Encoding": "gzip"})
    assert r.headers["content-encoding"] == "gzip" and r.content == model.read_bytes()


def test_3mf_not_packed(client, admin, tmp_path):
    write_3mf(tmp_path / "w.3mf")
    r = client.post("/api/files", files={"file": ("Würfel.3mf", (tmp_path / "w.3mf").read_bytes(), "model/3mf")})
    assert r.status_code == 200, r.text
    g = client.get(f"/api/files/{r.json()['id']}/model", headers={"Accept-Encoding": "gzip"})
    assert g.status_code == 200 and "content-encoding" not in g.headers
    assert not list((config.FILES_DIR / str(r.json()["id"])).glob("*.gz"))


def test_delete_removes_packed_copy(client, admin):
    f = _upload(client, "Weg.stl", 18.0)
    d = config.FILES_DIR / str(f["id"])
    store._pack_stl(d / "model.stl")
    assert client.delete(f"/api/files/{f['id']}").status_code == 200
    assert not d.exists()
