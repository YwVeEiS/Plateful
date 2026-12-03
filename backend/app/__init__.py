import os
from pathlib import Path

# Optionally mounted code under /code (development, updates without a new image): version and packages are in files there
CODE_DIR = Path(os.environ.get("CODE_DIR", "/code"))
_IMAGE_REQUIREMENTS = Path("/app/requirements.txt")


def current_version() -> str:
    """Version of the running code; with /code from /code/VERSION, otherwise from the image build."""
    try:
        v = (CODE_DIR / "VERSION").read_text().strip()
        if v and Path(__file__).resolve().is_relative_to(CODE_DIR.resolve()):
            return v
    except OSError:
        pass
    return os.environ.get("PLATEFUL_VERSION", "dev")


def requirements_ok() -> bool:
    """False if the code under /code needs newer Python packages than the image has installed."""
    try:
        return (CODE_DIR / "requirements.txt").read_bytes() == _IMAGE_REQUIREMENTS.read_bytes()
    except OSError:
        return True


__version__ = current_version()
