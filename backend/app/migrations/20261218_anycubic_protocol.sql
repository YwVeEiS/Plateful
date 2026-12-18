-- Anycubic printers in LAN Mode (Kobra S1 and family) next to Klipper, Bambu and Prusa: allow the "anycubic"
-- protocol. The table is rebuilt to change the CHECK constraint; foreign keys are off while migrations run, so jobs,
-- slices and the rest that point to a printer stay.
CREATE TABLE printers_new (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    model       TEXT NOT NULL,
    protocol    TEXT NOT NULL CHECK (protocol IN ('moonraker', 'bambu', 'prusalink', 'anycubic')),
    host        TEXT NOT NULL,
    port        INTEGER,
    serial      TEXT,
    access_code TEXT,
    settings    TEXT NOT NULL DEFAULT '{}',
    sort        INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO printers_new SELECT id, name, model, protocol, host, port, serial, access_code, settings, sort, created_at
    FROM printers;
DROP TABLE printers;
ALTER TABLE printers_new RENAME TO printers;
