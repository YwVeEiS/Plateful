"""Printer models from the engine's profile folder (every printer Orca knows, one entry per nozzle size).

Model ids:
- the built-in ids in catalog.MODELS (snapmaker_u1, bambu_p1s, bambu_x1c) keep their hand-tuned settings,
- `orca:<machine profile name>` for any other system printer, e.g. `orca:Voron 2.4 350 0.4 nozzle`,
- `user:<id>` for a printer profile the user imported (resolved through a hook, see userprofiles).

Process and filament profiles are matched to a printer the way Orca does it: `compatible_printers`
(inherited values count) or, when that is empty, `compatible_printers_condition`. Filaments without any
restriction (OrcaFilamentLibrary, "Generic PLA @System") are used when the printer has none of its own.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable

from .profiles import Library, ProfileError, first_value

ORCA = "orca:"
USER = "user:"

PLATES_BAMBU = ["textured", "smooth", "shimmer", "supertack", "cool", "engineering"]
PLATES_OTHER = ["textured", "smooth", "shimmer"]
QUALITY_TARGETS = {"fast": 0.28, "standard": 0.20, "fine": 0.12}

_lock = threading.Lock()
_cache: dict[tuple[int, str], object] = {}
user_resolver: Callable[[int], dict] | None = None  # set by userprofiles


def _cached(lib: Library, key: str, make):
    k = (id(lib), key)
    if k not in _cache:
        value = make()
        with _lock:
            _cache.setdefault(k, value)
    return _cache[k]


def clear_cache() -> None:
    with _lock:
        _cache.clear()


# --- compatible_printers_condition ---------------------------------------------------------

_TOKEN = re.compile(
    r"""\s*(?:
    (?P<regex>/(?:\\.|[^/\\])*/)
  | (?P<str>"(?:\\.|[^"\\])*")
  | (?P<num>-?\d+(?:\.\d+)?)
  | (?P<op>==|!=|=~|!~|<=|>=|<|>|\(|\)|!|\[|\])
  | (?P<word>[A-Za-z_][A-Za-z0-9_]*)
)""",
    re.X,
)


class _CondError(Exception):
    pass


def _tokens(s: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    s = s.strip()
    while pos < len(s):
        m = _TOKEN.match(s, pos)
        if not m or m.end() == pos:
            raise _CondError(s[pos : pos + 20])
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
        pos = m.end()
    return out


def _value(machine: dict, key: str, index: int | None):
    v = machine.get(key)
    if isinstance(v, list):
        v = v[index or 0] if v and (index or 0) < len(v) else None
    if isinstance(v, str) and key == "printer_notes":
        return v
    return v


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def condition_matches(cond: str, machine: dict) -> bool:
    """Evaluate the small expression language Orca uses in compatible_printers_condition
    (`printer_notes=~/.*MK4S.*/ and nozzle_diameter[0]==0.4`). Anything it can't read counts as not matching."""
    if not cond or not cond.strip():
        return True
    try:
        toks = _tokens(cond)
    except _CondError:
        return False
    pos = 0

    def peek():
        return toks[pos] if pos < len(toks) else (None, None)

    def take():
        nonlocal pos
        t = peek()
        pos += 1
        return t

    def operand():
        kind, v = take()
        if kind == "op" and v == "(":
            r = expr()
            if take() != ("op", ")"):
                raise _CondError("(")
            return ("bool", r)
        if kind == "op" and v == "!":
            return ("bool", not to_bool(operand()))
        if kind == "word" and v in ("not",):
            return ("bool", not to_bool(operand()))
        if kind == "word" and v in ("true", "false"):
            return ("bool", v == "true")
        if kind == "word":
            index = None
            if peek() == ("op", "["):
                take()
                k2, n = take()
                if k2 != "num" or take() != ("op", "]"):
                    raise _CondError("[")
                index = int(float(n))
            return ("val", _value(machine, v, index))
        if kind == "num":
            return ("val", v)
        if kind == "str":
            return ("val", v[1:-1].replace('\\"', '"'))
        if kind == "regex":
            return ("regex", v[1:-1])
        raise _CondError(str(v))

    def to_bool(o):
        k, v = o
        if k == "bool":
            return v
        if k == "val":
            if isinstance(v, str):
                return v not in ("", "0", "false")
            return bool(v)
        raise _CondError("regex")

    def comparison():
        left = operand()
        kind, v = peek()
        if kind == "op" and v in ("==", "!=", "=~", "!~", "<", ">", "<=", ">="):
            take()
            right = operand()
            if v in ("=~", "!~"):
                if right[0] != "regex":
                    raise _CondError("=~")
                text = "" if left[1] is None else str(left[1])
                hit = re.search(right[1], text, re.S) is not None
                return hit if v == "=~" else not hit
            a, b = left[1], right[1]
            na, nb = _num(a), _num(b)
            if na is not None and nb is not None:
                a, b = na, nb
            else:
                a, b = "" if a is None else str(a), "" if b is None else str(b)
            if v == "==":
                return a == b
            if v == "!=":
                return a != b
            if isinstance(a, str) or isinstance(b, str):
                raise _CondError("<>")
            return {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[v]
        return to_bool(left)

    def conj():
        r = comparison()
        while peek() == ("word", "and"):
            take()
            r = comparison() and r
        return r

    def expr():
        r = conj()
        while peek() == ("word", "or"):
            take()
            r = conj() or r
        return r

    try:
        result = expr()
        if pos != len(toks):
            return False
        return bool(result)
    except (_CondError, re.error, IndexError, KeyError):
        return False


# --- listing -----------------------------------------------------------------------------


def _vendor_of(lib: Library, machine: str) -> str | None:
    hit = lib.raw("machine", machine)
    return hit[0] if hit else None


# Anycubic printers with LAN Mode in their original firmware (Kobra S1 / S1 Max, Kobra 3, 4, X); other Anycubic
# printers (and these with Rinkhals, chosen when adding) are reached over Moonraker
ANYCUBIC_LAN = ("Anycubic Kobra S1", "Anycubic Kobra 3", "Anycubic Kobra 4", "Anycubic Kobra X")


def protocol_for(vendor: str, machine: str = "") -> str:
    """How Plateful talks to printers of this Orca vendor: Bambu over MQTT/FTPS, Prusa over PrusaLink,
    Anycubic's LAN Mode printers over their own MQTT, everything else over Moonraker (Klipper)."""
    if vendor == "Anycubic" and machine.startswith(ANYCUBIC_LAN):
        return "anycubic"
    return {"BBL": "bambu", "Prusa": "prusalink"}.get(vendor, "moonraker")


def _model_protocol(vendor: str, machine_name: str, flat: dict, label: str | None) -> str:
    """protocol_for, plus imported printer profiles that name an Anycubic LAN printer (e.g. a Kobra S1 Max profile
    from a newer Orca, which may inherit from a generic printer)."""
    proto = protocol_for(vendor, machine_name)
    if proto == "moonraker":
        names = (str(first_value(flat.get("printer_model")) or ""), label or "")
        if any(n.startswith(ANYCUBIC_LAN) for n in names):
            return "anycubic"
    return proto


def protocols_for(protocol: str) -> tuple[str, ...]:
    """Protocols a printer of this model may use: an Anycubic LAN printer can run Rinkhals (Klipper) instead."""
    return ("anycubic", "moonraker") if protocol == "anycubic" else (protocol,)


def machine_list(lib: Library) -> list[dict]:
    """All instantiable system printers: [{id, label, vendor, model, nozzle, protocol}]."""

    def make():
        out = []
        for name in lib.names("machine"):
            vendor = _vendor_of(lib, name)
            try:
                flat = lib.flat("machine", name, vendor)
            except ProfileError:
                continue
            if not flat.get("printable_area"):
                continue
            nozzle = str(first_value(flat.get("nozzle_diameter")) or "")
            out.append(
                {
                    "id": ORCA + name,
                    "label": name,
                    "vendor": vendor,
                    "model": str(flat.get("printer_model") or name),
                    "nozzle": nozzle,
                    "protocol": protocol_for(vendor, name),
                }
            )
        out.sort(key=lambda x: (x["vendor"].lower(), x["model"].lower(), _num(x["nozzle"]) or 0))
        return out

    return _cached(lib, "machine_list", make)


def universal(lib: Library, kind: str) -> list[str]:
    """Profiles without any printer restriction (e.g. "Generic PLA @System")."""

    def make():
        out = []
        for name in lib.names(kind):
            try:
                d = lib.flat(kind, name)
            except ProfileError:
                continue
            if not d.get("compatible_printers") and not d.get("compatible_printers_condition"):
                out.append(name)
        return out

    return _cached(lib, f"universal\0{kind}", make)


def compatible(lib: Library, kind: str, machine_name: str, machine_flat: dict) -> list[str]:
    """Process or filament profiles Orca would offer for this printer."""

    def make():
        own, universal = [], []
        printers = lib.printers_for(machine_name)
        for name in lib.names(kind):
            try:
                d = lib.flat(kind, name)
            except ProfileError:
                continue
            cp = d.get("compatible_printers") or []
            if cp:
                if any(p in cp for p in printers):
                    own.append(name)
                continue
            cond = d.get("compatible_printers_condition") or ""
            if cond:
                if condition_matches(str(cond), machine_flat):
                    own.append(name)
            else:
                universal.append(name)
        return own or universal

    return _cached(lib, f"compat\0{kind}\0{machine_name}", make)


# --- model dicts ---------------------------------------------------------------------------


def _layer(lib: Library, name: str) -> float | None:
    try:
        d = lib.flat("process", name)
    except ProfileError:
        return None
    v = d.get("layer_height")
    return 0.2 if v is None else _num(first_value(v))  # Orca's default when no profile sets it


_PREFER = {"fast": ("draft", "standard"), "standard": ("standard", "optimal"), "fine": ("fine", "standard")}


def qualities(lib: Library, processes: list[str], nozzle: float | None = None) -> dict:
    """Fast/standard/fine: the process whose layer height is closest to the target, scaled for bigger
    or smaller nozzles (0.6 mm: 0.42/0.30/0.18)."""
    out = {}
    scale = (nozzle or 0.4) / 0.4
    for q, base_target in QUALITY_TARGETS.items():
        target = base_target * scale
        best = None
        for name in processes:
            lh = _layer(lib, name)
            if lh is None:
                continue
            low = name.lower()
            score = (round(abs(lh - target), 3), not any(w in low for w in _PREFER[q]), len(name))
            if best is None or score < best[0]:
                best = (score, name)
        if best:
            out[q] = best[1]
    if out:
        for q in QUALITY_TARGETS:
            out.setdefault(q, out.get("standard") or next(iter(out.values())))
    return out


def model_from_machine(lib: Library, model_id: str, machine_name: str, flat: dict, label: str | None = None) -> dict:
    vendor = _vendor_of(lib, machine_name) or "Custom"
    bambu = vendor == "BBL"
    processes = compatible(lib, "process", machine_name, flat)
    nozzles = flat.get("nozzle_diameter") or ["0.4"]
    return {
        "label": label or machine_name,
        "protocol": _model_protocol(vendor, machine_name, flat, label),
        "vendor": vendor,
        "machine": machine_name,
        "machine_flat": flat,
        "quality": qualities(lib, processes, _num(first_value(nozzles))),
        "plates": PLATES_BAMBU if bambu else PLATES_OTHER,
        "default_plate": "textured",
        "tools": 4 if bambu else max(1, len(nozzles) if isinstance(nozzles, list) else 1),
        "output": "gcode.3mf" if bambu else "gcode",
        "filament_vendor": "Bambu Lab" if bambu else "",
        "nozzle": str(first_value(nozzles) or ""),
        "generic": True,
    }


def orca_model(lib: Library, model_id: str) -> dict:
    name = model_id[len(ORCA) :]

    def make():
        vendor = _vendor_of(lib, name)
        if vendor is None:
            raise KeyError(model_id)
        try:
            flat = lib.flat("machine", name, vendor)
        except ProfileError:
            raise KeyError(model_id) from None
        if str(lib.raw("machine", name, vendor)[1].get("instantiation", "true")) != "true":
            raise KeyError(model_id)
        return model_from_machine(lib, model_id, name, flat)

    return _cached(lib, f"model\0{model_id}", make)


def is_dynamic(model_id: str) -> bool:
    return isinstance(model_id, str) and (model_id.startswith(ORCA) or model_id.startswith(USER))


def user_model(model_id: str) -> dict:
    if user_resolver is None:
        raise KeyError(model_id)
    try:
        pid = int(model_id[len(USER) :])
    except ValueError:
        raise KeyError(model_id) from None
    return user_resolver(pid)
