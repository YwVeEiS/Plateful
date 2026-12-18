"""SQLite access and schema migrations."""
import json
import logging
import os
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from starlette.requests import HTTPConnection

from . import config

# Frozen at 10 entries (user_version 10): never change or extend this list. New schema changes go into
# a file in migrations/ (see MIGRATIONS_DIR), so parallel branches don't fight over the numbering.
MIGRATIONS: list[str] = [
    # 1: accounts, sessions, invitations, settings of the installation
    """
    CREATE TABLE users (
        id            INTEGER PRIMARY KEY,
        username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
        display_name  TEXT NOT NULL DEFAULT '',
        password_hash TEXT NOT NULL,
        role          TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
        disabled      INTEGER NOT NULL DEFAULT 0,
        settings      TEXT NOT NULL DEFAULT '{}',
        created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY,
        user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        expires_at TEXT NOT NULL,
        user_agent TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX sessions_user ON sessions(user_id);

    CREATE TABLE invites (
        code       TEXT PRIMARY KEY,
        created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
        note       TEXT NOT NULL DEFAULT '',
        role       TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
        max_uses   INTEGER NOT NULL DEFAULT 1,
        used_count INTEGER NOT NULL DEFAULT 0,
        expires_at TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE password_resets (
        token_hash TEXT PRIMARY KEY,
        user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        expires_at TEXT NOT NULL
    );

    CREATE TABLE app_settings (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    """,
    # 2: printers, model files, slice results, print jobs (queue)
    """
    CREATE TABLE printers (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL,
        model       TEXT NOT NULL,
        protocol    TEXT NOT NULL CHECK (protocol IN ('moonraker', 'bambu')),
        host        TEXT NOT NULL,
        port        INTEGER,
        serial      TEXT,
        access_code TEXT,
        settings    TEXT NOT NULL DEFAULT '{}',
        sort        INTEGER NOT NULL DEFAULT 0,
        created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE files (
        id         INTEGER PRIMARY KEY,
        user_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
        name       TEXT NOT NULL,
        ext        TEXT NOT NULL,
        size       INTEGER NOT NULL,
        sha256     TEXT NOT NULL,
        analysis   TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX files_user ON files(user_id, created_at);

    CREATE TABLE slices (
        id          INTEGER PRIMARY KEY,
        file_id     INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
        user_id     INTEGER REFERENCES users(id) ON DELETE SET NULL,
        printer_id  INTEGER REFERENCES printers(id) ON DELETE SET NULL,
        model       TEXT NOT NULL,
        params      TEXT NOT NULL DEFAULT '{}',
        status      TEXT NOT NULL DEFAULT 'queued',
        result      TEXT NOT NULL DEFAULT '{}',
        error       TEXT,
        created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        finished_at TEXT
    );
    CREATE INDEX slices_file ON slices(file_id);

    CREATE TABLE jobs (
        id          INTEGER PRIMARY KEY,
        slice_id    INTEGER NOT NULL REFERENCES slices(id) ON DELETE CASCADE,
        printer_id  INTEGER NOT NULL REFERENCES printers(id) ON DELETE CASCADE,
        user_id     INTEGER REFERENCES users(id) ON DELETE SET NULL,
        name        TEXT NOT NULL,
        status      TEXT NOT NULL DEFAULT 'queued',
        mapping     TEXT NOT NULL DEFAULT '[]',
        options     TEXT NOT NULL DEFAULT '{}',
        remote_file TEXT,
        error       TEXT,
        position    INTEGER NOT NULL DEFAULT 0,
        created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        started_at  TEXT,
        finished_at TEXT
    );
    CREATE INDEX jobs_printer ON jobs(printer_id, status, position);
    """,
    # 3: access tokens (other programs, MCP) and push subscriptions
    """
    CREATE TABLE api_tokens (
        id          INTEGER PRIMARY KEY,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name        TEXT NOT NULL,
        token_hash  TEXT NOT NULL UNIQUE,
        prefix      TEXT NOT NULL,
        created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        last_used   TEXT
    );
    CREATE TABLE push_subs (
        id          INTEGER PRIMARY KEY,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        endpoint    TEXT NOT NULL UNIQUE,
        p256dh      TEXT NOT NULL,
        auth        TEXT NOT NULL,
        user_agent  TEXT,
        prefs       TEXT NOT NULL DEFAULT '{}',
        created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        last_ok     TEXT
    );
    """,
    # 4: library: deleted models keep their history (file gone, entry stays)
    """
    ALTER TABLE files ADD COLUMN deleted_at TEXT;
    """,
    # 5: credentials per account for other services (MakerWorld token), never sent out
    """
    CREATE TABLE user_secrets (
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        key         TEXT NOT NULL,
        value       TEXT NOT NULL,
        updated_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, key)
    );
    """,
    # 6: spools: usage per job (for statistics and costs), spools created by Plateful
    """
    CREATE TABLE spool_usage (
        id          INTEGER PRIMARY KEY,
        job_id      INTEGER REFERENCES jobs(id) ON DELETE CASCADE,
        printer_id  INTEGER REFERENCES printers(id) ON DELETE SET NULL,
        spool_id    INTEGER,
        tool        INTEGER,
        filament    INTEGER NOT NULL DEFAULT 0,
        material    TEXT,
        color       TEXT,
        grams       REAL NOT NULL,
        cost        REAL,
        booked      INTEGER NOT NULL DEFAULT 0,
        created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX spool_usage_job ON spool_usage(job_id);
    CREATE INDEX spool_usage_spool ON spool_usage(spool_id);

    CREATE TABLE spool_meta (
        spool_id    INTEGER PRIMARY KEY,
        auto        INTEGER NOT NULL DEFAULT 0,
        checked_at  TEXT
    );
    """,
    # 7: own slicer profiles (filament, process): values on top of a system profile, visible to everyone
    """
    CREATE TABLE user_profiles (
        id          INTEGER PRIMARY KEY,
        user_id     INTEGER REFERENCES users(id) ON DELETE SET NULL,
        kind        TEXT NOT NULL CHECK (kind IN ('filament', 'process')),
        name        TEXT NOT NULL,
        inherits    TEXT NOT NULL DEFAULT '',
        data        TEXT NOT NULL DEFAULT '{}',
        created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX user_profiles_kind ON user_profiles(kind, name);
    """,
    # printer profiles (kind 'machine') next to filament and process
    """
    CREATE TABLE user_profiles_new (
        id          INTEGER PRIMARY KEY,
        user_id     INTEGER REFERENCES users(id) ON DELETE SET NULL,
        kind        TEXT NOT NULL CHECK (kind IN ('filament', 'process', 'machine')),
        name        TEXT NOT NULL,
        inherits    TEXT NOT NULL DEFAULT '',
        data        TEXT NOT NULL DEFAULT '{}',
        created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    INSERT INTO user_profiles_new SELECT id, user_id, kind, name, inherits, data, created_at, updated_at
        FROM user_profiles;
    DROP TABLE user_profiles;
    ALTER TABLE user_profiles_new RENAME TO user_profiles;
    CREATE INDEX user_profiles_kind ON user_profiles(kind, name);
    """,
    # Prusa printers (PrusaLink) next to Klipper and Bambu. Runs with foreign keys off (see migrate()),
    # otherwise dropping the old table would delete the jobs and slices that point to it.
    """
    CREATE TABLE printers_new (
        id          INTEGER PRIMARY KEY,
        name        TEXT NOT NULL,
        model       TEXT NOT NULL,
        protocol    TEXT NOT NULL CHECK (protocol IN ('moonraker', 'bambu', 'prusalink')),
        host        TEXT NOT NULL,
        port        INTEGER,
        serial      TEXT,
        access_code TEXT,
        settings    TEXT NOT NULL DEFAULT '{}',
        sort        INTEGER NOT NULL DEFAULT 0,
        created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    INSERT INTO printers_new SELECT id, name, model, protocol, host, port, serial, access_code, settings, sort,
        created_at FROM printers;
    DROP TABLE printers;
    ALTER TABLE printers_new RENAME TO printers;
    """,
    # notifications kept for apps without Web Push (Android polls /api/push/notices)
    """
    CREATE TABLE IF NOT EXISTS notices (
        id          INTEGER PRIMARY KEY,
        user_id     INTEGER REFERENCES users(id) ON DELETE CASCADE,
        kind        TEXT NOT NULL,
        title       TEXT NOT NULL,
        body        TEXT NOT NULL,
        url         TEXT NOT NULL,
        tag         TEXT NOT NULL,
        created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,
]


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, timeout=15, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    _tune(conn)
    return conn


def _tune(conn: sqlite3.Connection) -> None:
    """Per connection: fewer fsyncs (safe with WAL: a crash only loses the last commits, never corrupts),
    temporary tables in memory, 8 MB page cache."""
    if conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal":
        conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.execute("PRAGMA cache_size = -8000")


def migrate() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        _tune(conn)   # a new database only becomes WAL here
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        # tables are rebuilt to change CHECK constraints; foreign keys off so ON DELETE doesn't fire
        # (can only be switched outside a transaction)
        conn.execute("PRAGMA foreign_keys = OFF")
        for i, sql in enumerate(MIGRATIONS[version:], start=version + 1):
            conn.executescript("BEGIN;" + sql + f"; PRAGMA user_version = {i}; COMMIT;")
        _migrate_files(conn)
        bad = conn.execute("PRAGMA foreign_key_check").fetchall()
        if bad:
            logging.getLogger("plateful.db").warning("foreign key check after migration: %s", bad[:5])
        conn.execute("PRAGMA foreign_keys = ON")
        # once per start: refresh the planner statistics where they are missing or outdated
        # (0x10000 = look at all tables, not only those this connection used; analysis_limit keeps it quick)
        conn.execute("PRAGMA analysis_limit = 400")
        conn.execute("PRAGMA optimize = 0x10002")
    finally:
        conn.close()


# Migrations after the 10 in MIGRATIONS: one file per change, YYYYMMDD_<feature>.sql, applied in name order
# and remembered by name in schema_migrations. Each runs in its own transaction with foreign keys off.
MIGRATIONS_DIR = Path(__file__).parent / "migrations"
MIGRATION_NAME = re.compile(r"^\d{8}_[a-z0-9_]+\.sql$")


def migration_files() -> list[Path]:
    if not MIGRATIONS_DIR.is_dir():
        return []
    files = sorted(MIGRATIONS_DIR.glob("*.sql"), key=lambda p: p.name)
    bad = [p.name for p in files if not MIGRATION_NAME.match(p.name)]
    if bad:
        raise RuntimeError(f"migration file names must look like YYYYMMDD_feature.sql: {bad}")
    return files


def _migrate_files(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
    )
    done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
    for path in migration_files():
        if path.name in done:
            continue
        sql = path.read_text(encoding="utf-8")
        # the name is checked by MIGRATION_NAME, so it is safe inside the SQL string
        conn.executescript(
            "BEGIN;\n" + sql + f"\n;INSERT INTO schema_migrations(name) VALUES ('{path.name}'); COMMIT;"
        )


# scope key: a connection the request middleware (main.Gate) already opened to look up the session; the request's
# get_db takes it over instead of opening a second one
SCOPE_CONN = "plateful.db"


def get_db(conn_: HTTPConnection) -> Iterator[sqlite3.Connection]:
    """FastAPI dependency: one connection per request."""
    conn = conn_.scope.pop(SCOPE_CONN, None) or connect()
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection):
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


def rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def row(cur) -> dict | None:
    r = cur.fetchone()
    return dict(r) if r else None


# --- Settings of the installation (key/value, values as JSON) ----------

APP_DEFAULTS: dict[str, Any] = {
    "instance_name": "Plateful",
    "default_language": "auto",  # auto | de | en
    "accent": "blue",
    "spoolman_url": os.environ.get("SPOOLMAN_URL", "").strip(),  # empty = no spool management
    "price_per_kg": 20.0,  # cost when a spool has no price
    "currency": "EUR",
    "price_per_kwh": 0.35,  # electricity price for the estimated power cost of a print
    "detect_url": os.environ.get("DETECT_URL", "").strip(),  # Obico ML API, empty = no failure detection
    "detect_token": "",
    "detect_base": "",  # Plateful's address for the ML API, empty = automatic
    "timelapse_keep_days": 90,  # gallery: copies that are not favorites are deleted after this many days …
    "timelapse_max_gb": 20,  # … or, oldest first, when all copies together are bigger
}
SECRET_SETTINGS = ("detect_token",)


def get_app_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    out = dict(APP_DEFAULTS)
    for r in conn.execute("SELECT key, value FROM app_settings"):
        if r["key"] in APP_DEFAULTS:
            out[r["key"]] = json.loads(r["value"])
    return out


def shown_app_settings(s: dict[str, Any]) -> dict[str, Any]:
    """For output: secret values only as "set"."""
    out = {k: v for k, v in s.items() if k not in SECRET_SETTINGS}
    for k in SECRET_SETTINGS:
        out[f"{k}_set"] = bool(s.get(k))
    return out


def set_app_settings(conn: sqlite3.Connection, values: dict[str, Any]) -> dict[str, Any]:
    for k, v in values.items():
        if k in APP_DEFAULTS:
            conn.execute(
                "INSERT INTO app_settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (k, json.dumps(v)),
            )
    return get_app_settings(conn)
