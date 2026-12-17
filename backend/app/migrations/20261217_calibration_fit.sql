-- K2 (fit): the clearance a printer needs for parts that fit into each other, per material. Information only
-- (shown in the app, a model can take it as xy_hole_compensation on request), not a profile value.
CREATE TABLE printer_fits (
    printer_id     INTEGER NOT NULL REFERENCES printers(id) ON DELETE CASCADE,
    material       TEXT NOT NULL,
    clearance      REAL NOT NULL,
    calibration_id INTEGER REFERENCES calibrations(id) ON DELETE SET NULL,
    user_id        INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (printer_id, material)
);
