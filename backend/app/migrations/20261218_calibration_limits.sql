-- K3 (overhangs and bridges): the steepest overhang and the longest bridge a printer prints cleanly, per material.
-- Used by the smart settings (lib/detect.js) instead of the fixed limits, not a profile value.
CREATE TABLE printer_limits (
    printer_id     INTEGER NOT NULL REFERENCES printers(id) ON DELETE CASCADE,
    material       TEXT NOT NULL,
    overhang_angle REAL NOT NULL,
    bridge_length  REAL NOT NULL,
    calibration_id INTEGER REFERENCES calibrations(id) ON DELETE SET NULL,
    user_id        INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (printer_id, material)
);
