-- B6 maintenance reminders: per printer and task the last time it was done, an own interval (NULL = default,
-- 0 = no reminder) and when the reminder went out (NULL = not yet for this round). The counters (prints, hours)
-- come from the jobs since done_at, so nothing else is stored.
CREATE TABLE maintenance (
    id          INTEGER PRIMARY KEY,
    printer_id  INTEGER NOT NULL REFERENCES printers(id) ON DELETE CASCADE,
    task        TEXT NOT NULL,
    interval    REAL,
    done_at     TEXT,
    done_by     INTEGER REFERENCES users(id) ON DELETE SET NULL,
    notified_at TEXT,
    UNIQUE (printer_id, task)
);
