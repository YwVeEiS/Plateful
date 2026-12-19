"""What does this message mean? Explains what a paused or failed printer reports.

Bambu sends codes: print_error (8 hex digits, state["error"] = "bambu_XXXXXXXX") and HMS codes
(state["message"] = "AAAAAAAA_BBBBBBBB;…"). Their texts come from the HMS files of Bambu Studio
(built by docker/build-hms.py into HMS_DIR, see THIRD_PARTY.md), plus a link to the Bambu wiki.
Klipper sends plain text: a short list of the common messages gets a key, the web app has the text
and the steps for it. Anything unknown stays raw text, as before.

Only reads the state the printer already reported; nothing is sent to a printer.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from .types import JSON

LANGS = ("de", "en")
_ASSETS = Path(__file__).resolve().parent.parent / "assets" / "hms"
WIKI_HMS = "https://e.bambulab.com/index.php?e={code}&s=device_hms&lang={lang}"
WIKI_HOME = "https://wiki.bambulab.com/{lang}/hms/home"

_HMS_RE = re.compile(r"^([0-9A-F]{8})_([0-9A-F]{8})$")
_ERR_RE = re.compile(r"^bambu_([0-9A-F]{8})$")

# Klipper (and Moonraker) messages: key for the web app, named groups become parameters
KLIPPER = [
    ("thermal_runaway", re.compile(r"thermal runaway", re.I)),
    ("heater_not_heating", re.compile(r"Heater (?P<heater>\S+) not heating at expected rate", re.I)),
    ("thermistor", re.compile(r"ADC out of range", re.I)),
    ("move_out_of_range", re.compile(r"Move out of range", re.I)),
    ("must_home", re.compile(r"Must home( axis)? first", re.I)),
    ("extrude_cold", re.compile(r"Extrude below minimum temp", re.I)),
    ("extrude_too_long", re.compile(r"Extrude only move too long", re.I)),
    ("probe", re.compile(r"Probe triggered prior to movement|No trigger on probe", re.I)),
    ("endstop", re.compile(r"Endstop (?P<axis>\S+) still triggered", re.I)),
    ("driver", re.compile(r"TMC '?(?P<stepper>[\w ]+?)'? reports (?:error|GSTAT)", re.I)),
    (
        "mcu",
        re.compile(
            r"Lost communication with MCU|MCU '?[\w ]*'? shutdown|Timer too close|"
            r"mcu '?[\w ]*'?: Unable to connect",
            re.I,
        ),
    ),
    ("filament_runout", re.compile(r"run ?out|filament (?:sensor|switch)|no filament|filament not detected", re.I)),
]


def hms_dirs() -> list[Path]:
    env = os.environ.get("HMS_DIR")
    return ([Path(env)] if env else []) + [_ASSETS]


@lru_cache(maxsize=4)
def _texts(lang: str) -> JSON | None:
    for d in hms_dirs():
        f = d / f"hms_{lang}.json"
        if f.is_file():
            try:
                data: JSON = json.loads(f.read_text(encoding="utf-8"))
                return data
            except (OSError, ValueError):
                return None
    return None


def reload() -> None:
    _texts.cache_clear()


def _lookup(part: str, code: str, lang: str, prefix: str | None) -> str | None:
    for lg in (lang, "en"):
        data = _texts(lg)
        if not data:
            continue
        text = ((data.get("types") or {}).get(prefix or "") or {}).get(part, {}).get(code) or (
            data.get("base") or {}
        ).get(part, {}).get(code)
        if text:
            return str(text)
    return None


def _topic(code: str) -> str:
    """Rough area of an HMS / print_error code: decides the steps the web app shows."""
    module, sub = code[:4], code[4:6]
    if module[:2] in ("07", "12", "18"):
        return "ams"
    if module == "0C00":
        return "camera"
    if module == "0300":
        if sub in ("01", "80"):
            return "bed_heater"
        if sub in ("02", "1C"):
            return "nozzle_heater"
        if sub in ("03", "04", "17"):
            return "fan"
        if sub in ("0A", "0B", "0C", "0D", "1A", "1B"):
            return "plate"
        if sub in ("10", "11", "20", "E5"):
            return "motion"
    return "general"


def _dashed(code: str) -> str:
    return "_".join(code[i : i + 4] for i in range(0, len(code), 4))


def explain_bambu(state: Mapping[str, Any], serial: str | None, lang: str) -> list[JSON]:
    prefix = (serial or "")[:3].upper() or None
    items = []
    m = _ERR_RE.match(str(state.get("error") or ""))
    if m:
        code = m.group(1)
        items.append(
            {
                "kind": "print_error",
                "code": code,
                "display": _dashed(code),
                "text": _lookup("error", code, lang, prefix),
                "topic": _topic(code),
                "wiki": WIKI_HOME.format(lang=lang),
            }
        )
    for part in str(state.get("message") or "").split(";"):
        m = _HMS_RE.match(part.strip().upper())
        if not m:
            continue
        code = m.group(1) + m.group(2)
        items.append(
            {
                "kind": "hms",
                "code": code,
                "display": _dashed(code),
                "text": _lookup("hms", code, lang, prefix),
                "topic": _topic(code),
                "wiki": WIKI_HMS.format(code=code, lang=lang),
            }
        )
    return items


def explain_text(text: str) -> JSON | None:
    """A Klipper message → {"kind": "klipper", "key", "params", "raw"}, None if unknown."""
    for key, rx in KLIPPER:
        m = rx.search(text)
        if m:
            params = {k: v for k, v in m.groupdict().items() if v}
            return {"kind": "klipper", "key": key, "params": params, "raw": text}
    return None


def explain(state: Mapping[str, Any], protocol: str, serial: str | None = None, lang: str = "de") -> JSON:
    """What the printer reports, explained: {"items": [...]}; an empty list if there's nothing to explain."""
    lang = lang if lang in LANGS else "de"
    state = state or {}
    if protocol == "bambu":
        items = explain_bambu(state, serial, lang)
        if not items and state.get("error"):
            items = [{"kind": "unknown", "raw": str(state["error"])}]
        return {"items": items}
    items, seen = [], set()
    for raw in (state.get("error"), state.get("message")):
        raw = str(raw or "").strip()
        if not raw or raw in seen:
            continue
        seen.add(raw)
        items.append(explain_text(raw) or {"kind": "unknown", "raw": raw})
    return {"items": items}
