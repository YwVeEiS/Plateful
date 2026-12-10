-- Feature 11: timelapse gallery. Copies of the printers' timelapses on the server, linked to the print.
-- deleted_at: copy removed (by hand or cleanup); the row stays so the video is not copied again automatically.
CREATE TABLE timelapses (
    id          INTEGER PRIMARY KEY,
    printer_id  INTEGER REFERENCES printers(id) ON DELETE SET NULL,
    job_id      INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    name        TEXT NOT NULL DEFAULT '',
    remote_name TEXT NOT NULL,
    file        TEXT,
    thumb       TEXT,
    size        INTEGER NOT NULL DEFAULT 0,
    seconds     REAL,
    favorite    INTEGER NOT NULL DEFAULT 0,
    recorded_at TEXT,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    deleted_at  TEXT
);
CREATE INDEX timelapses_printer ON timelapses(printer_id, remote_name);
CREATE INDEX timelapses_job ON timelapses(job_id);
