"""Schema migrations: the 10 built-in ones (user_version) plus files in app/migrations/."""

import sqlite3
from pathlib import Path

import pytest

from app import config, db


@pytest.fixture()
def fresh(tmp_path, monkeypatch):
    """Empty data folder and an empty migrations folder of our own."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "data" / "plateful.db")
    files = tmp_path / "migrations"
    files.mkdir()
    monkeypatch.setattr(db, "MIGRATIONS_DIR", files)
    return files


def _q(sql, *args):
    conn = sqlite3.connect(config.DB_PATH)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def _applied():
    return [r[0] for r in _q("SELECT name FROM schema_migrations ORDER BY name")]


def test_builtin_list_is_frozen():
    assert len(db.MIGRATIONS) == 10


def test_real_files_are_named_right():
    # the real folder exists (packaged with the app) and every file follows YYYYMMDD_feature.sql
    assert db.MIGRATIONS_DIR.is_dir()
    for p in db.MIGRATIONS_DIR.iterdir():
        if p.suffix == ".sql":
            assert db.MIGRATION_NAME.match(p.name), p.name


def test_empty_db(fresh):
    (fresh / "20261210_a.sql").write_text("CREATE TABLE a_test (id INTEGER PRIMARY KEY);")
    db.migrate()
    assert _q("PRAGMA user_version")[0][0] == 10
    assert _applied() == ["20261210_a.sql"]
    assert _q("SELECT COUNT(*) FROM a_test")[0][0] == 0
    assert _q("SELECT applied_at FROM schema_migrations")[0][0]


def test_db_at_version_10(fresh):
    # an existing installation: built-in migrations done, no schema_migrations table yet
    config.DATA_DIR.mkdir(parents=True)
    conn = sqlite3.connect(config.DB_PATH, isolation_level=None)
    for i, sql in enumerate(db.MIGRATIONS, start=1):
        conn.executescript("BEGIN;" + sql + f"; PRAGMA user_version = {i}; COMMIT;")
    conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES ('u', 'U', 'x', 'admin')")
    conn.close()
    assert not _q("SELECT name FROM sqlite_master WHERE name = 'schema_migrations'")

    (fresh / "20261210_b.sql").write_text("ALTER TABLE users ADD COLUMN b_test TEXT NOT NULL DEFAULT 'x';")
    db.migrate()
    assert _q("PRAGMA user_version")[0][0] == 10
    assert _applied() == ["20261210_b.sql"]
    assert _q("SELECT username, b_test FROM users") == [("u", "x")]


def test_twice_runs_each_file_once(fresh):
    # without IF NOT EXISTS: a second run would fail if the file ran again
    (fresh / "20261210_a.sql").write_text("CREATE TABLE a_test (id INTEGER PRIMARY KEY);")
    db.migrate()
    db.migrate()
    (fresh / "20261211_b.sql").write_text("INSERT INTO a_test(id) VALUES (1);")
    db.migrate()
    db.migrate()
    assert _applied() == ["20261210_a.sql", "20261211_b.sql"]
    assert _q("SELECT COUNT(*) FROM a_test")[0][0] == 1


def test_name_order(fresh):
    # the later file needs the earlier one, whatever order the folder lists them in
    (fresh / "20261212_second.sql").write_text("INSERT INTO c_test VALUES (2);")
    (fresh / "20261201_first.sql").write_text("CREATE TABLE c_test (v INTEGER); INSERT INTO c_test VALUES (1);")
    db.migrate()
    assert _applied() == ["20261201_first.sql", "20261212_second.sql"]
    assert [r[0] for r in _q("SELECT v FROM c_test ORDER BY rowid")] == [1, 2]


def test_failed_file_is_rolled_back(fresh):
    (fresh / "20261210_bad.sql").write_text("CREATE TABLE d_test (id INTEGER); INSERT INTO nope VALUES (1);")
    with pytest.raises(sqlite3.Error):
        db.migrate()
    assert _applied() == []
    assert not _q("SELECT name FROM sqlite_master WHERE name = 'd_test'")
    # fixed file: next start applies it
    (fresh / "20261210_bad.sql").write_text("CREATE TABLE d_test (id INTEGER);")
    db.migrate()
    assert _applied() == ["20261210_bad.sql"]


def test_bad_name_is_refused(fresh):
    (fresh / "add-stuff.sql").write_text("SELECT 1;")
    with pytest.raises(RuntimeError):
        db.migrate()


def test_rebuild_with_foreign_keys_off(fresh):
    # rebuilding a parent table (e.g. new CHECK) must not cascade-delete the children
    db.migrate()
    conn = db.connect()
    conn.execute("INSERT INTO users(username, display_name, password_hash, role) VALUES ('u', 'U', 'x', 'admin')")
    conn.execute("INSERT INTO sessions(token_hash, user_id, expires_at) VALUES ('t', 1, '2999-01-01')")
    conn.close()
    cols = ", ".join(r[1] for r in _q("PRAGMA table_info(users)"))
    create = _q("SELECT sql FROM sqlite_master WHERE name = 'users'")[0][0]
    (fresh / "20261210_rebuild.sql").write_text(
        create.replace("CREATE TABLE users", "CREATE TABLE users_new") + ";"
        f"INSERT INTO users_new({cols}) SELECT {cols} FROM users;"
        "DROP TABLE users; ALTER TABLE users_new RENAME TO users;"
    )
    db.migrate()
    assert _q("SELECT COUNT(*) FROM sessions")[0][0] == 1
    conn = db.connect()
    try:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()


def test_remove_spoolman(fresh):
    # an installation that used Spoolman: setting, spools created by Plateful, manual assignments per printer
    src = Path(db.__file__).parent / "migrations" / "20261226_remove_spoolman.sql"
    config.DATA_DIR.mkdir(parents=True)
    conn = sqlite3.connect(config.DB_PATH, isolation_level=None)
    for i, sql in enumerate(db.MIGRATIONS, start=1):
        conn.executescript("BEGIN;" + sql + f"; PRAGMA user_version = {i}; COMMIT;")
    conn.execute("INSERT INTO app_settings(key, value) VALUES ('spoolman_url', '\"http://s.invalid\"')")
    conn.execute("INSERT INTO app_settings(key, value) VALUES ('price_per_kg', '25')")
    conn.execute("INSERT INTO spool_meta(spool_id, auto) VALUES (1, 1)")
    conn.execute(
        "INSERT INTO printers(name, model, protocol, host, settings) VALUES ('A', 'm', 'bambu', 'x', ?)",
        ('{"spools": {"0": {"id": 3, "fp": "PLA|#FFFFFF"}}, "power_w": 100}',),
    )
    conn.execute("INSERT INTO printers(name, model, protocol, host, settings) VALUES ('B', 'm', 'bambu', 'y', '{}')")
    conn.close()
    (fresh / src.name).write_text(src.read_text())
    db.migrate()
    assert _q("SELECT key FROM app_settings ORDER BY key") == [("price_per_kg",)]
    assert not _q("SELECT name FROM sqlite_master WHERE name = 'spool_meta'")
    assert _q("SELECT settings FROM printers ORDER BY id") == [('{"power_w":100}',), ("{}",)]
    assert _q("SELECT name FROM sqlite_master WHERE name = 'spool_usage'")  # usage per job stays
