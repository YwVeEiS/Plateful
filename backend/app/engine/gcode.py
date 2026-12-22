"""Read results from the G-code and insert preview images."""

from __future__ import annotations

import base64
import re
import struct
import zipfile
import zlib
from pathlib import Path

_TIME_RE = re.compile(r"(\d+)\s*([dhms])")


def parse_duration(s: str) -> int:
    """ "1d 2h 3m 4s" → seconds."""
    mult = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    return sum(int(n) * mult[u] for n, u in _TIME_RE.findall(s or ""))


def _floats(s: str) -> list[float]:
    out = []
    for part in s.split(","):
        try:
            out.append(round(float(part.strip()), 2))
        except ValueError:
            out.append(0.0)
    return out


def stats_from_text(head: str, tail: str) -> dict:
    """Time, grams per filament, layers from the header and footer comments of the G-code (Orca)."""
    st: dict = {}
    for line in (head + "\n" + tail).splitlines():
        if not line.startswith(";"):
            continue
        k, _, v = line[1:].partition("=")
        k, v = k.strip(), v.strip()
        if not v:
            k2, _, v2 = line[1:].partition(":")
            k, v = k2.strip(), v2.strip()
        if k == "estimated printing time (normal mode)":
            st["seconds"] = parse_duration(v)
        elif k == "model printing time" and "total estimated time:" in line:
            # Bambu header: "; model printing time: 4m 31s; total estimated time: 10m 16s"
            st.setdefault("seconds", parse_duration(line.split("total estimated time:")[1]))
        elif k == "filament used [g]":
            st["grams"] = _floats(v)
        elif k == "filament used [mm]":
            st["mm"] = _floats(v)
        elif k == "total filament used [g]":
            st["grams_total"] = round(float(v or 0), 2)
        elif k in ("total layer number", "total layers count"):
            try:
                st["layers"] = int(v)
            except ValueError:
                pass
        elif k == "max_z_height":
            try:
                st["height"] = float(v)
            except ValueError:
                pass
        elif k == "filament_type":
            st["filament_type"] = [x.strip() for x in v.split(";")]
        elif k == "filament_colour":
            st["filament_colour"] = [x.strip() for x in v.split(";")]
        elif k == "filament_settings_id":
            st["filament_settings"] = [x.strip().strip('"') for x in v.split(";")]
        elif k == "first_layer_bed_temperature":
            st["bed_temp"] = _floats(v)[0] if v else None
        elif k == "curr_bed_type":
            st["bed_type"] = v
    if "grams_total" not in st and st.get("grams"):
        st["grams_total"] = round(sum(st["grams"]), 2)
    return st


def stats_from_bytes(data: bytes) -> dict:
    return stats_from_text(data[:20000].decode(errors="ignore"), data[-60000:].decode(errors="ignore"))


def used_filaments(data: bytes, count: int) -> list[int]:
    """Which filaments (0-based) the G-code really uses: from the grams, otherwise from T commands."""
    st = stats_from_bytes(data)
    grams = st.get("grams") or []
    used = [i for i, g in enumerate(grams[:count]) if g > 0]
    if used:
        return used
    tools = {int(m) for m in re.findall(rb"^T(\d)\s*$", data, re.M)}
    return sorted(t for t in tools if t < count) or [0]


# --- Vorschaubilder -----------------------------------------------------------------


def png_size(png: bytes) -> tuple[int, int]:
    if png[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    return struct.unpack(">II", png[16:24])


def klipper_thumbnail_block(png: bytes) -> str:
    w, h = png_size(png)
    b64 = base64.b64encode(png).decode()
    lines = [f"; thumbnail begin {w}x{h} {len(b64)}"]
    lines += [f"; {b64[i : i + 78]}" for i in range(0, len(b64), 78)]
    lines.append("; thumbnail end")
    return "\n;\n" + "\n".join(lines) + "\n;\n"


def insert_thumbnails(gcode: bytes, pngs: list[bytes]) -> bytes:
    """Put preview images (Moonraker/Klipper format) after the header block. Existing ones stay."""
    if not pngs or b"; thumbnail begin" in gcode[:400000]:
        return gcode
    block = "".join(klipper_thumbnail_block(p) for p in pngs).encode()
    marker = b"; HEADER_BLOCK_END\n"
    i = gcode.find(marker, 0, 20000)
    if i >= 0:
        i += len(marker)
        return gcode[:i] + block + gcode[i:]
    return block + gcode


def solid_png(w: int, h: int, rgb=(200, 200, 200)) -> bytes:
    """Single-colour PNG (fallback when the web app sent no image)."""
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def rewrite_3mf(src: Path, dst: Path, replace: dict[str, bytes], drop=frozenset()) -> None:
    """Copy a 3MF and replace or add single entries, leave out the ones in drop."""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        seen = set()
        for item in zin.infolist():
            if item.filename in drop:
                continue
            if item.filename in replace:
                zout.writestr(item.filename, replace[item.filename])
                seen.add(item.filename)
            else:
                zout.writestr(item, zin.read(item.filename))
        for name, data in replace.items():
            if name not in seen:
                zout.writestr(name, data)
