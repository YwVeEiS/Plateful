-- Feature 8: queue across printers. An order waits until a fitting printer is free, is sliced for that printer
-- and then started (after "Plate is clear", or on its own on printers with "Use the next free plate").
CREATE TABLE orders (
    id          INTEGER PRIMARY KEY,
    user_id     INTEGER REFERENCES users(id) ON DELETE CASCADE,
    file_id     INTEGER REFERENCES files(id) ON DELETE CASCADE,
    name        TEXT NOT NULL DEFAULT '',
    spec        TEXT NOT NULL DEFAULT '{}',     -- printer independent part of the slice request
    wants       TEXT NOT NULL DEFAULT '[]',     -- [{type, color}] per filament of the model
    color_mode  TEXT NOT NULL DEFAULT 'similar' CHECK (color_mode IN ('similar', 'any', 'exact')),
    allowed     TEXT NOT NULL DEFAULT '[]',     -- printer ids, empty = every printer
    skipped     TEXT NOT NULL DEFAULT '[]',     -- printers passed over with "Another printer"
    status      TEXT NOT NULL DEFAULT 'waiting'
                CHECK (status IN ('waiting', 'slicing', 'ready', 'sending', 'printing', 'done', 'failed',
                                  'cancelled')),
    printer_id  INTEGER REFERENCES printers(id) ON DELETE SET NULL,
    slice_id    INTEGER REFERENCES slices(id) ON DELETE SET NULL,
    job_id      INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    position    INTEGER NOT NULL DEFAULT 0,
    reason      TEXT,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX orders_status ON orders(status, position);
CREATE INDEX orders_slice ON orders(slice_id);
CREATE INDEX orders_job ON orders(job_id);
