"""Filament materials: the names Plateful offers, base materials and default temperatures.

Used by the printers (filament set by hand, printers/slots.py) and the engine (calibration ranges).
"""

from __future__ import annotations

MATERIALS = (
    "PLA",
    "PETG",
    "ABS",
    "ASA",
    "TPU",
    "PC",
    "PA",
    "PLA-CF",
    "PETG-CF",
    "PET-CF",
    "PA-CF",
    "PVA",
    "HIPS",
    "PP",
)

# nozzle temperature range and bed temperature, when the profile doesn't say
TEMPS = {
    "PLA": (190, 230, 60),
    "PETG": (220, 260, 70),
    "PET": (250, 280, 70),
    "ABS": (240, 270, 100),
    "ASA": (240, 270, 100),
    "TPU": (200, 240, 45),
    "PC": (260, 290, 110),
    "PA": (260, 290, 90),
    "PVA": (190, 220, 60),
    "HIPS": (220, 250, 100),
    "PP": (220, 250, 80),
}


def base_material(material: str) -> str:
    """PLA-CF → PLA, PETG-HF → PETG."""
    return (material or "").upper().split("-")[0].split(" ")[0]


def temps(material: str, lo=None, hi=None) -> tuple[int, int, int]:
    d = TEMPS.get(base_material(material), TEMPS["PLA"])
    try:
        lo_, hi_ = int(float(lo)), int(float(hi))
        if 150 <= lo_ <= hi_ <= 350:
            return lo_, hi_, d[2]
    except (TypeError, ValueError):
        pass
    return d
