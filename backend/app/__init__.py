import os
from pathlib import Path

# Optional eingebundener Code unter /code (Entwicklung, Updates ohne neues Image): Version und Pakete stehen dort in Dateien
CODE_DIR = Path(os.environ.get("CODE_DIR", "/code"))
_IMAGE_REQUIREMENTS = Path("/app/requirements.txt")


def current_version() -> str:
    """Version des laufenden Codes; mit /code aus /code/VERSION, sonst aus dem Image-Build."""
    try:
        v = (CODE_DIR / "VERSION").read_text().strip()
        if v and Path(__file__).resolve().is_relative_to(CODE_DIR.resolve()):
            return v
    except OSError:
        pass
    return os.environ.get("PLATEFUL_VERSION", "dev")


def requirements_ok() -> bool:
    """False, wenn der Code unter /code neuere Python-Pakete verlangt, als im Image installiert sind."""
    try:
        return (CODE_DIR / "requirements.txt").read_bytes() == _IMAGE_REQUIREMENTS.read_bytes()
    except OSError:
        return True


__version__ = current_version()
