"""requirements-device.txt (apps) must pin the same versions as requirements.txt (server), just fewer packages."""

from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent


def _pins(name: str) -> dict[str, str]:
    out = {}
    for line in (BACKEND / name).read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            pkg, _, ver = line.partition("==")
            out[pkg.strip().lower()] = ver.strip()
    return out


def test_device_requirements_follow_server():
    server, device = _pins("requirements.txt"), _pins("requirements-device.txt")
    assert device, "requirements-device.txt is empty"
    for pkg, ver in device.items():
        assert server.get(pkg) == ver, f"{pkg}=={ver} differs from requirements.txt ({server.get(pkg)})"
    # only server-side extras may be left out
    assert set(server) - set(device) == {"pywebpush"}
