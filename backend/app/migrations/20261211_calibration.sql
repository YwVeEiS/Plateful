-- Feature 3 (guided calibration): one row per calibration test, test files stay out of the library
CREATE TABLE calibrations (
    id           INTEGER PRIMARY KEY,
    user_id      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    printer_id   INTEGER REFERENCES printers(id) ON DELETE CASCADE,
    tool         INTEGER NOT NULL DEFAULT 0,
    kind         TEXT NOT NULL CHECK (kind IN ('flow', 'pa', 'temp')),
    material     TEXT NOT NULL DEFAULT '',
    base_profile TEXT NOT NULL DEFAULT '{}',
    params       TEXT NOT NULL DEFAULT '{}',
    file_id      INTEGER REFERENCES files(id) ON DELETE SET NULL,
    slice_id     INTEGER REFERENCES slices(id) ON DELETE SET NULL,
    job_id       INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    status       TEXT NOT NULL DEFAULT 'prepared'
                 CHECK (status IN ('prepared', 'sliced', 'printing', 'printed', 'applied', 'discarded')),
    choice       INTEGER,
    value        REAL,
    profile_id   INTEGER REFERENCES user_profiles(id) ON DELETE SET NULL,
    created_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX calibrations_user ON calibrations(user_id, id);
CREATE INDEX calibrations_printer ON calibrations(printer_id, status);
ALTER TABLE files ADD COLUMN kind TEXT NOT NULL DEFAULT 'model';
