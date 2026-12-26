"""More colours than slots: filaments whose layers don't overlap share one tool/AMS slot, the spool is swapped
during the print.

The model is sliced with all its filaments (own colour, own flush volumes, own prime tower wipes); only at the
start the printer maps several of them to the same slot (Bambu `ams_mapping`, U1 `MAP_TABLE`, which takes up to
32 filaments on its 4 tools). This module

- reads from the G-code which layers each filament uses (`scan`, stored with the slice result),
- plans the swaps for a mapping (`plan`): per slot the colours in the order of their layers, overlaps and
  different materials on one slot are conflicts,
- suggests a slot for a colour that has none (`suggest`),
- writes the pause before the first layer of each new colour into the job's copy of the G-code (`insert_pauses`).

Layers are counted 1-based from the layer markers (`;LAYER_CHANGE` Orca, `; CHANGE_LAYER` Bambu), as the
printers report them. A filament counts as used on every layer it extrudes on, prime tower and flushing included.
"""

from __future__ import annotations

import hashlib
import re
import zipfile
from pathlib import Path

from ..printers.matching import SIMILAR, color_distance, norm_type

MAX_TOOL = 64  # T255, T1000 … on Bambu are no filaments
MARKER = "; PLATEFUL_SWAP"
PAUSE_BAMBU = "M400 U1"  # Bambu's pause (machine_pause_gcode of its profiles)
PAUSE_KLIPPER = "PAUSE"  # the U1's M600 only calls PAUSE

_LINE = re.compile(
    rb"^(?:;[ \t]?(?P<layer>LAYER_CHANGE|CHANGE_LAYER)[ \t\r]*$"
    rb"|T(?P<t>\d+)[ \t\r]*(?:;|$)"
    rb"|M620 S(?P<m620>\d+)A"
    rb"|G[123]\b[^\n;]*?\bE(?P<e>[-+]?\d*\.?\d+)"
    rb"|G92\b[^\n;]*?\bE(?P<e0>[-+]?\d*\.?\d+)"
    rb"|M8(?P<mode>[23])\b)",
    re.M,
)


def _events(data: bytes):
    """(layer, kind, value, byte offset) for every layer marker ("L"), tool change ("T") and extrusion ("E")."""
    layer = 0
    tool = 0
    absolute = False
    last_e = 0.0
    for m in _LINE.finditer(data):
        if m["layer"]:
            layer += 1
            yield layer, "L", layer, m.start()
            continue
        t = m["t"] or m["m620"]
        if t is not None:
            n = int(t)
            if n < MAX_TOOL and n != tool:
                tool = n
                yield layer, "T", n, m.start()
            continue
        if m["mode"]:
            absolute = m["mode"] == b"2"
            continue
        if m["e0"] is not None:
            last_e = float(m["e0"])
            continue
        e = float(m["e"])
        moved = e - last_e if absolute else e
        if absolute:
            last_e = e
        if layer and moved > 0:
            yield layer, "E", tool, m.start()


def _walk(data: bytes) -> dict[int, dict]:
    """Per filament: first/last layer, the tool change that started its first use ("on": event number, "on_at":
    byte offset, "on_layer"), its last extrusion ("off", "off_at") and the first change after it ("release")."""
    fils: dict[int, dict] = {}
    tool, act, act_at, act_layer = 0, -1, 0, 0
    for i, (layer, kind, v, at) in enumerate(_events(data)):
        if kind == "T":
            f = fils.get(tool)
            if f and f["release"] is None and layer:
                f["release"] = [layer, v]
            tool, act, act_at, act_layer = v, i, at, layer
        elif kind == "E":
            f = fils.get(v)
            if f is None:
                f = fils[v] = {"first": layer, "on": act, "on_at": act_at, "on_layer": act_layer or layer}
            f.update(last=layer, off=i, off_at=at, release=None)
    return fils


def scan(data: bytes) -> dict:
    """What the slice result keeps (JSON keys): per filament its first and last layer ("spans"), the order of its
    first and last use in the G-code ("order": [event of the tool change before its first use, event of its last
    extrusion, layer of that tool change]) and the first tool change after its last use ("releases":
    [layer, next filament])."""
    fils = _walk(data)
    return {
        "spans": {str(k): [f["first"], f["last"]] for k, f in sorted(fils.items())},
        "order": {str(k): [f["on"], f["off"], f["on_layer"]] for k, f in sorted(fils.items())},
        "releases": {str(k): f["release"] for k, f in sorted(fils.items()) if f["release"]},
    }


def _info(result: dict) -> dict[int, dict]:
    """Per filament from the slice result: first, last, on, off, on_layer."""
    out: dict[int, dict] = {}
    order = result.get("order") or {}
    for k, v in (result.get("spans") or {}).items():
        try:
            f = int(k)
            o = order.get(k) or order.get(str(f)) or [0, 0, v[0]]
            out[f] = {"first": int(v[0]), "last": int(v[1]), "on": int(o[0]), "off": int(o[1]), "on_layer": int(o[2])}
        except (TypeError, ValueError, IndexError):
            continue
    return out


def _hex(c) -> str | None:
    s = str(c or "").strip().lstrip("#")
    return "#" + s[:6].upper() if re.fullmatch(r"[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?", s) else None


def _same(a: str | None, b: str | None) -> bool:
    return a == b if a is None or b is None else color_distance(a, b) <= SIMILAR


def _groups(fils: list[int], colors: list[str | None], info: dict[int, dict]) -> list[dict]:
    """Filaments of one slot by colour (similar colours = the same spool), in the order of their first use."""
    groups: list[dict] = []
    for f in sorted(fils, key=lambda f: (info[f]["on"], f)):
        c = colors[f] if f < len(colors) else None
        g = next((g for g in groups if _same(g["color"], c)), None)
        if g is None:
            groups.append({"color": c, "filaments": [f]})
        else:
            g["filaments"].append(f)
    for g in groups:
        fs = [info[f] for f in g["filaments"]]
        g["first"], g["last"] = min(x["first"] for x in fs), max(x["last"] for x in fs)
        g["on"], g["off"] = min(x["on"] for x in fs), max(x["off"] for x in fs)
        g["starter"] = min(g["filaments"], key=lambda f: info[f]["on"])
        g["ender"] = max(g["filaments"], key=lambda f: info[f]["off"])
    groups.sort(key=lambda g: (g["on"], g["filaments"][0]))
    return groups


def plan(result: dict, mapping: list[int], tools: list[dict] | None = None, live: bool = False) -> dict:
    """Swaps for this mapping (tool/slot per filament, -1 = unused); live: the printer can swap a slot that
    isn't in the toolhead while printing (AMS).

    → {"swaps": [...], "conflicts": [...], "start": [...], "colors": n, "slots": n, "known": bool}
    - swap: {"n", "tool", "from": [filaments], "to": [filaments], "from_color", "to_color", "type",
      "after": last layer of the old colour, "pause": layer of the pause (right before the new colour starts),
      "free": layer in which the old filament leaves the toolhead (None: it stays until the pause),
      "live": the spool can be swapped while printing, before the pause is reached}
    - conflict: {"kind": "overlap" | "material", "tool", "a", "b", "a_color", "b_color", "from", "to"}
    - start: per slot with a swap the colour that must be in it at the start, "ok" = the loaded spool has it
    known = False: the slice has no layer information (sliced before this feature): no plan."""
    info = _info(result)
    out: dict = {"swaps": [], "conflicts": [], "start": [], "colors": 0, "slots": 0, "known": bool(info)}
    if not info:
        return out
    colors = [_hex(c) for c in result.get("filament_colours") or []]
    types = [norm_type(t) for t in result.get("filament_types") or []]
    releases = {int(k): v for k, v in (result.get("releases") or {}).items() if str(k).isdigit()}
    by_index = {t.get("index"): t for t in tools or []}
    by_tool: dict[int, list[int]] = {}
    for f, t in enumerate(mapping):
        if t is not None and t >= 0 and f in info:
            by_tool.setdefault(t, []).append(f)
    out["slots"] = len(by_tool)
    for tool, fils in sorted(by_tool.items()):
        groups = _groups(fils, colors, info)
        out["colors"] += len(groups)
        if len(groups) < 2:
            continue
        typed = [f for f in fils if f < len(types) and types[f]]
        other = next((f for f in typed if types[f] != types[typed[0]]), None) if typed else None
        if other is not None:
            out["conflicts"].append(_conflict("material", tool, typed[0], other, colors, info))
            continue
        spool = _hex((by_index.get(tool) or {}).get("color"))
        out["start"].append(
            {
                "tool": tool,
                "filament": groups[0]["starter"],
                "color": groups[0]["color"],
                "ok": spool is None or color_distance(spool, groups[0]["color"]) <= SIMILAR,
            }
        )
        for g0, g1 in zip(groups, groups[1:]):
            if g0["off"] > g1["on"]:
                out["conflicts"].append(_conflict("overlap", tool, g0["ender"], g1["starter"], colors, info))
                continue
            rel = releases.get(g0["ender"])
            free = rel[0] if rel and rel[1] < len(mapping) and mapping[rel[1]] != tool else None
            out["swaps"].append(
                {
                    "tool": tool,
                    "from": g0["filaments"],
                    "to": g1["filaments"],
                    "from_color": g0["color"],
                    "to_color": g1["color"],
                    "type": types[g1["starter"]] if g1["starter"] < len(types) else None,
                    "after": g0["last"],
                    "pause": info[g1["starter"]]["on_layer"],
                    "on": g1["on"],
                    "free": free,
                    "live": bool(live and free is not None),
                }
            )
    out["swaps"].sort(key=lambda s: (s["on"], s["tool"]))
    for i, s in enumerate(out["swaps"], 1):
        s["n"] = i
    return out


def shared_slots(mapping: list[int], colors: list, used: list[int] | None = None) -> list[dict]:
    """Slots that several different colours are mapped onto while nothing swaps the spool: they all print in the
    spool's colour. Similar colours count as one, unknown colours as none; used: only these filaments.

    → [{"tool", "filaments": [per colour the filaments], "colors": [per colour its colour]}]"""
    hexes = [_hex(c) for c in colors]
    keep = set(range(len(mapping))) if used is None else set(used)
    by_tool: dict[int, list[dict]] = {}
    for f, t in enumerate(mapping):
        c = hexes[f] if f < len(hexes) else None
        if t is None or t < 0 or f not in keep or c is None:
            continue
        groups = by_tool.setdefault(t, [])
        g = next((g for g in groups if _same(g["color"], c)), None)
        if g is None:
            groups.append({"color": c, "filaments": [f]})
        else:
            g["filaments"].append(f)
    return [
        {"tool": t, "filaments": [g["filaments"] for g in gs], "colors": [g["color"] for g in gs]}
        for t, gs in sorted(by_tool.items())
        if len(gs) > 1
    ]


def _conflict(kind: str, tool: int, a: int, b: int, colors: list, info: dict[int, dict]) -> dict:
    lo = max(info[a]["first"], info[b]["first"])
    hi = min(info[a]["last"], info[b]["last"])
    return {
        "kind": kind,
        "tool": tool,
        "a": a,
        "b": b,
        "a_color": colors[a] if a < len(colors) else None,
        "b_color": colors[b] if b < len(colors) else None,
        "from": lo if lo <= hi else None,
        "to": hi if lo <= hi else None,
    }


def suggest(result: dict, mapping: list[int], tools: list[dict], live: bool = False) -> list[int] | None:
    """A mapping without conflicts that keeps the loaded spools in use: a filament whose colour its slot's spool
    doesn't have, while another filament on that slot has it, moves to the slot where it fits after the colour
    there (one that can be swapped while printing first, then the longest time to swap). None if the mapping has
    no conflict or nothing better is found."""
    if not plan(result, mapping, tools, live)["conflicts"]:
        return None
    info = _info(result)
    colors = [_hex(c) for c in result.get("filament_colours") or []]
    types = [norm_type(t) for t in result.get("filament_types") or []]
    usable = [t for t in tools or [] if not t.get("empty") and t.get("index") is not None]
    by_index = {t["index"]: t for t in usable}
    m = list(mapping)

    def fits_spool(f: int, tool: int) -> bool:
        c = _hex((by_index.get(tool) or {}).get("color"))
        return c is not None and f < len(colors) and color_distance(c, colors[f]) <= SIMILAR

    movable = [
        f
        for f, t in enumerate(m)
        if t is not None
        and t >= 0
        and f in info
        and not fits_spool(f, t)
        and any(g != f and m[g] == t and fits_spool(g, t) for g in range(len(m)))
    ]
    for f in sorted(movable, key=lambda f: info[f]["on"], reverse=True):
        best: tuple[tuple, int] | None = None
        ftype = types[f] if f < len(types) else ""
        for t in usable:
            ttype = norm_type(t.get("type"))
            if ftype and ttype and ftype != ttype:
                continue
            trial = list(m)
            trial[f] = t["index"]
            p = plan(result, trial, tools, live)
            if any(c["tool"] == t["index"] for c in p["conflicts"]):
                continue
            start = next((s for s in p["start"] if s["tool"] == t["index"]), None)
            if start and not start["ok"]:
                continue
            sw = next((s for s in p["swaps"] if f in s["to"]), None)
            gap = sw["pause"] - sw["after"] if sw else 0
            key = (0 if sw and sw["live"] else 1, -gap)
            if best is None or key < best[0]:
                best = (key, t["index"])
        if best is not None:
            m[f] = best[1]
    if m == list(mapping) or plan(result, m, tools, live)["conflicts"]:
        return None
    return m


COLOR_NAMES = {  # for the notifications (German like the other push texts)
    "Schwarz": "#000000",
    "Weiß": "#FFFFFF",
    "Grau": "#808080",
    "Silber": "#C0C0C0",
    "Rot": "#D00000",
    "Dunkelrot": "#7A0A0A",
    "Orange": "#FF8000",
    "Gelb": "#FFE000",
    "Grün": "#20A020",
    "Dunkelgrün": "#0A5A1E",
    "Hellblau": "#60B0F0",
    "Blau": "#1040D0",
    "Dunkelblau": "#0A1A60",
    "Lila": "#8020B0",
    "Pink": "#FF60B0",
    "Braun": "#6B3A1A",
    "Beige": "#E8D8B0",
}


def color_name(color: str | None) -> str:
    """ "Weiß (#FFFFFF)": the nearest plain colour word and the code."""
    c = _hex(color)
    if not c:
        return "die neue Farbe"
    name = min(COLOR_NAMES, key=lambda n: color_distance(COLOR_NAMES[n], c))
    return f"{name} ({c})"


def pause_command(output: str) -> str:
    return PAUSE_BAMBU if output.endswith(".gcode.3mf") else PAUSE_KLIPPER


_BLOCK = b"\n; Change Tool"  # start of the U1's tool change block (change_filament_gcode)


def insert_pauses(data: bytes, swaps: list[dict], command: str) -> bytes:
    """A pause (with a marker comment) right before the tool change that starts each swap's new colour: as late
    as possible, so a spool swapped while printing costs no waiting at all. Positions come from the events of this
    very G-code (the slice result's "on"); on the U1 the pause goes before the whole tool change block."""
    want = {int(s["on"]): s for s in swaps}
    if not want:
        return data
    offs: dict[int, int] = {}
    prev_e = 0
    for i, (_layer, kind, _v, at) in enumerate(_events(data)):
        if kind == "E":
            prev_e = at
        if i in want:
            offs[i] = at
            if kind == "T":
                blk = data.rfind(_BLOCK, max(prev_e, at - 6000), at)
                if blk >= 0:
                    offs[i] = blk + 1
        if len(offs) == len(want):
            break
    if len(offs) != len(want):
        raise ValueError("swap_position_missing")
    parts, last = [], 0
    for i, at in sorted(offs.items(), key=lambda x: x[1]):
        s = want[i]
        parts.append(data[last:at])
        parts.append(
            f"{MARKER} {s['n']} tool {s['tool']} {s.get('from_color') or ''} -> {s.get('to_color') or ''}\n"
            f"{command}\n".encode()
        )
        last = at
    parts.append(data[last:])
    return b"".join(parts)


def write_job_copy(src: Path, dst: Path, swaps: list[dict]) -> None:
    """The slice output with the pauses: G-code directly, Bambu's .gcode.3mf with the plate's G-code and its MD5."""
    cmd = pause_command(src.name)
    if not src.name.endswith(".gcode.3mf"):
        dst.write_bytes(insert_pauses(src.read_bytes(), swaps, cmd))
        return
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        names = zin.namelist()
        gnames = [n for n in names if n.startswith("Metadata/plate_") and n.endswith(".gcode")]
        new: dict[str, bytes] = {}
        for g in gnames:
            data = insert_pauses(zin.read(g), swaps, cmd)
            new[g] = data
            if f"{g}.md5" in names:
                new[f"{g}.md5"] = hashlib.md5(data).hexdigest().upper().encode()
        for item in zin.infolist():
            if item.filename in new:
                zout.writestr(item.filename, new[item.filename])
            else:
                zout.writestr(item, zin.read(item.filename))
