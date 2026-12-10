-- Feature 9: hits of the failure detection (picture, score, boxes, feedback) and pictures/buttons on notices.
CREATE TABLE detections (
    id          INTEGER PRIMARY KEY,
    printer_id  INTEGER NOT NULL REFERENCES printers(id) ON DELETE CASCADE,
    job_id      INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    score       REAL NOT NULL,
    boxes       TEXT NOT NULL DEFAULT '[]',
    action      TEXT NOT NULL CHECK (action IN ('warn', 'pause')),
    image       TEXT,
    feedback    TEXT CHECK (feedback IN ('real', 'false')),
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX detections_printer ON detections(printer_id, id);
ALTER TABLE notices ADD COLUMN image TEXT;
ALTER TABLE notices ADD COLUMN actions TEXT;
