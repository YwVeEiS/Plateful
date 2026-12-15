"""Database and file I/O: indexes, connection settings, hash outside the event loop, packed layer preview."""
import asyncio
import gzip
import hashlib
import json
import os

import pytest

from app import config, db, printing
from app.engine import layers

from .test_layers import GCODE
from .test_library import _slice_and_job, _stl, _upload


def _indexes(conn, table):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = ?",
                                        (table,))}


def test_migration_indexes(client, admin):
    conn = db.connect()
    try:
        assert {"jobs_slice", "jobs_finished"} <= _indexes(conn, "jobs")
        applied = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        assert "20261214_perf_indexes.sql" in applied
        # the library query uses the index instead of building a temporary one each time
        plan = " | ".join(r[3] for r in conn.execute("EXPLAIN QUERY PLAN " + printing._LIBRARY_SQL, (1,)))
        assert "jobs_slice" in plan and "AUTOMATIC" not in plan
        # an installation that already has an index of that name (or runs the file again) doesn't fail
        conn.execute("DELETE FROM schema_migrations WHERE name = '20261214_perf_indexes.sql'")
    finally:
        conn.close()
    db.migrate()
    conn = db.connect()
    try:
        assert {"jobs_slice", "jobs_finished"} <= _indexes(conn, "jobs")
    finally:
        conn.close()


def test_connection_pragmas(client, admin):
    conn = db.connect()
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1   # NORMAL
        assert conn.execute("PRAGMA temp_store").fetchone()[0] == 2    # MEMORY
        assert conn.execute("PRAGMA cache_size").fetchone()[0] == -8000
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()


def test_synchronous_stays_full_without_wal(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "plain.db")
    conn = db.connect()
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] != "wal"
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2   # FULL, the default
    finally:
        conn.close()


def test_hash_outside_event_loop(client, admin, monkeypatch, tmp_path):
    """Without a hash from the upload (link import, samples) store_model hashes in a worker thread."""
    calls = []
    real = printing._sha256

    def spy(path):
        with pytest.raises(RuntimeError):   # no running event loop: we are in a worker thread
            asyncio.get_running_loop()
        calls.append(path)
        return real(path)

    monkeypatch.setattr(printing, "_sha256", spy)
    data = _stl(20.0)
    config.FILES_DIR.mkdir(parents=True, exist_ok=True)
    tmp = config.FILES_DIR / ".import-test"
    tmp.write_bytes(data)
    conn = db.connect()
    try:
        f = asyncio.run(printing.store_model(conn, {"id": admin["id"]}, tmp, "Hash.stl"))
        r = conn.execute("SELECT sha256, size FROM files WHERE id = ?", (f["id"],)).fetchone()
    finally:
        conn.close()
    assert len(calls) == 1
    assert r["sha256"] == hashlib.sha256(data).hexdigest() and r["size"] == len(data)


def test_sha256_chunks(tmp_path):
    p = tmp_path / "big.bin"
    data = os.urandom(3 * 1024 * 1024 + 17)   # more than one 1 MB chunk
    p.write_bytes(data)
    assert printing._sha256(p) == (hashlib.sha256(data).hexdigest(), len(data))


@pytest.fixture()
def sliced(client, admin):
    f = _upload(client, "Layers.stl")
    sid = _slice_and_job(f["id"], "done")
    conn = db.connect()
    try:
        conn.execute("UPDATE slices SET result = ? WHERE id = ?", (json.dumps({"plate": 1}), sid))
    finally:
        conn.close()
    w = config.SLICES_DIR / str(sid)
    w.mkdir(parents=True)
    (w / "plate_1.gcode").write_text(GCODE)
    return sid, w


def _get(client, sid, gz=True):
    return client.get(f"/api/slices/{sid}/layers.bin",
                      headers={"Accept-Encoding": "gzip" if gz else "identity"})


def test_layers_gz_stored_once(client, sliced, monkeypatch):
    sid, w = sliced
    expected = layers.parse(w / "plate_1.gcode")
    assert not (w / "layers.bin.gz").exists()   # older slice: no packed file yet
    r = _get(client, sid)
    assert r.status_code == 200 and r.headers["content-encoding"] == "gzip"
    assert r.content == expected   # the client unpacks it
    assert gzip.decompress((w / "layers.bin.gz").read_bytes()) == expected
    assert not list(w.glob("*.tmp"))

    # second request: only reads the file, packs nothing
    def no_pack(*a, **k):
        raise AssertionError("packed again")

    monkeypatch.setattr(printing.gzip, "compress", no_pack)
    r = _get(client, sid)
    assert r.status_code == 200 and r.content == expected
    # without gzip: the plain data
    r = _get(client, sid, gz=False)
    assert r.status_code == 200 and "content-encoding" not in r.headers and r.content == expected


def test_layers_gz_renewed(client, sliced):
    sid, w = sliced
    gcode = w / "plate_1.gcode"
    assert _get(client, sid).status_code == 200
    gz = w / "layers.bin.gz"

    # stored in an older format: packed again
    gz.write_bytes(gzip.compress(b"PLL1old"))
    assert _get(client, sid).content == layers.parse(gcode)
    assert gzip.decompress(gz.read_bytes())[:4] == layers.MAGIC

    # broken file: packed again
    gz.write_bytes(b"not gzip")
    assert _get(client, sid).content == layers.parse(gcode)

    # G-code newer than the packed file (sliced again): packed again
    gcode.write_text(GCODE.replace("X80 Y60", "X90 Y60"))
    old = gz.stat().st_mtime - 10
    os.utime(gz, (old, old))
    os.utime(w / "layers.bin", (old, old))
    assert _get(client, sid).content == layers.parse(gcode)
    assert gz.stat().st_mtime >= gcode.stat().st_mtime
