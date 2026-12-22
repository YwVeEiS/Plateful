"""The Orca profile library (system profiles plus the ones Plateful ships), loaded once.

Its own module so the catalog and the slicer both use it without importing each other.
"""

from __future__ import annotations

from pathlib import Path

from .. import config
from .profiles import Library

_library: Library | None = None

# printer profiles Plateful ships itself (e.g. Anycubic Kobra S1 Max, missing in Snapmaker Orca up to 2.4.2)
EXTRA_PROFILES = Path(__file__).resolve().parents[1] / "profiles_extra"


def library() -> Library:
    global _library
    if _library is None:
        _library = Library(config.ORCA_PROFILES, EXTRA_PROFILES)
    return _library
