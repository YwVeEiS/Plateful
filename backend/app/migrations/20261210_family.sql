-- Feature 13 (family mode): role 'requester' (may only wish for prints) and the wishes themselves.
-- users and invites are rebuilt to widen the CHECK on role (foreign keys are off while migrations run).
CREATE TABLE users_new (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name  TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user', 'requester')),
    disabled      INTEGER NOT NULL DEFAULT 0,
    settings      TEXT NOT NULL DEFAULT '{}',
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO users_new(id, username, display_name, password_hash, role, disabled, settings, created_at)
    SELECT id, username, display_name, password_hash, role, disabled, settings, created_at FROM users;
DROP TABLE users;
ALTER TABLE users_new RENAME TO users;

CREATE TABLE invites_new (
    code       TEXT PRIMARY KEY,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    note       TEXT NOT NULL DEFAULT '',
    role       TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user', 'requester')),
    max_uses   INTEGER NOT NULL DEFAULT 1,
    used_count INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO invites_new(code, created_by, note, role, max_uses, used_count, expires_at, created_at)
    SELECT code, created_by, note, role, max_uses, used_count, expires_at, created_at FROM invites;
DROP TABLE invites;
ALTER TABLE invites_new RENAME TO invites;

CREATE TABLE wishes (
    id            INTEGER PRIMARY KEY,
    user_id       INTEGER REFERENCES users(id) ON DELETE CASCADE,
    file_id       INTEGER REFERENCES files(id) ON DELETE SET NULL,
    name          TEXT NOT NULL DEFAULT '',
    colors        TEXT NOT NULL DEFAULT '[]',
    copies        INTEGER NOT NULL DEFAULT 1,
    note          TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'open'
                  CHECK (status IN ('open', 'approved', 'declined', 'queued', 'printing', 'done', 'cancelled')),
    decision_note TEXT NOT NULL DEFAULT '',
    decided_by    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    job_id        INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    order_id      INTEGER,
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    decided_at    TEXT,
    updated_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX wishes_user ON wishes(user_id, created_at);
CREATE INDEX wishes_status ON wishes(status);
CREATE INDEX wishes_job ON wishes(job_id);
