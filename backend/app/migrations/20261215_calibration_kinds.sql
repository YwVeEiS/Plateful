-- K1 (retraction, max volumetric speed): new test kinds. The kind is checked by the API (calibration.py), the table
-- no longer limits it, so later tests need no rebuild. Same columns, same data.
CREATE TABLE calibrations_new (
    id           INTEGER PRIMARY KEY,
    user_id      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    printer_id   INTEGER REFERENCES printers(id) ON DELETE CASCADE,
    tool         INTEGER NOT NULL DEFAULT 0,
    kind         TEXT NOT NULL,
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
INSERT INTO calibrations_new SELECT id, user_id, printer_id, tool, kind, material, base_profile, params, file_id,
    slice_id, job_id, status, choice, value, profile_id, created_at, updated_at FROM calibrations;
DROP TABLE calibrations;
ALTER TABLE calibrations_new RENAME TO calibrations;
CREATE INDEX calibrations_user ON calibrations(user_id, id);
CREATE INDEX calibrations_printer ON calibrations(printer_id, status);
