"""Filament set by hand per tool or AMS slot, for spools the printer doesn't recognise (no chip, never set).

Stored in the printer settings: `settings["slots"]["<index>"] = {type, color, sub_type, vendor, profile, fp}`.

- `profile` is an Orca filament profile (`{"name": …}`) or an own profile (`{"id": …}`), None = matching the material.
- `fp` is what the printer reported for this slot when the entry was saved. The entry applies while the printer still
  reports the same, or once it reports the entry itself (after writing it to the printer).
- Anything else means another spool and drops the entry: a chip was recognised, another type or colour, or the slot
  was reported empty.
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

# Bambu's ids for the generic filaments (tray_info_idx), when the profile has none
BAMBU_GENERIC = {
    "PLA": "GFL99",
    "PETG": "GFG99",
    "ABS": "GFB99",
    "ASA": "GFB98",
    "TPU": "GFU99",
    "PC": "GFC99",
    "PA": "GFN99",
    "PVA": "GFS99",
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


def fingerprint(t: dict) -> str:
    """What the printer reports for a slot, enough to tell a spool change."""
    if t.get("empty"):
        return "empty"
    chip = (t.get("uuid") or t.get("card_uid") or "").strip().upper()
    if chip:
        return f"chip:{chip}"
    return f"{(t.get('type') or '').upper()}|{(t.get('color') or '').upper()[:7]}"


def _adopted(entry: dict, t: dict) -> bool:
    """Does the printer now report the entry itself (it was written to the printer)?"""
    return (
        not t.get("empty")
        and (t.get("type") or "").upper() == (entry.get("type") or "").upper()
        and (t.get("color") or "").upper()[:7] == (entry.get("color") or "").upper()[:7]
    )


def _current(profile: dict | None) -> dict | None:
    """An Orca profile saved under a name Orca has since changed (`renamed_from`) is shown with its new name."""
    if not profile or profile.get("id") or not profile.get("name"):
        return profile
    from ..engine import slicer  # late: slicer pulls in a lot
    from ..engine.profiles import ProfileError

    try:
        name = slicer.library().current("filament", profile["name"])
    except (OSError, ProfileError):
        return profile
    return profile if name == profile["name"] else {**profile, "name": name}


def apply(t: dict, entry: dict) -> dict:
    out = {
        **t,
        "type": entry["type"],
        "color": entry["color"],
        "empty": False,
        "manual": True,
        "profile": _current(entry.get("profile")),
    }
    for k in ("sub_type", "vendor"):
        if entry.get(k):
            out[k] = entry[k]
    return out


def reconcile(tools: list[dict], slots: dict) -> tuple[list[dict], dict, bool]:
    """Tools as reported → (tools with the entries applied, entries still valid, whether entries changed).
    Entries for slots the printer doesn't report (offline, no AMS data yet) stay as they are."""
    if not slots or not tools:
        return tools, slots or {}, False
    kept = dict(slots)
    changed = False
    out = []
    for t in tools:
        key = str(t.get("index"))
        e = kept.get(key)
        if not e:
            out.append(t)
            continue
        fp = fingerprint(t)
        if fp != e.get("fp"):
            if _adopted(e, t):
                e = kept[key] = {**e, "fp": fp}
            else:
                kept.pop(key)
                changed = True
                out.append(t)
                continue
            changed = True
        out.append(apply(t, e))
    return out, kept, changed


def bambu_payload(index: int, entry: dict, info: dict, seq: str) -> dict:
    """MQTT command that sets the filament of an AMS slot (index ams*4 + tray) or the external spool (254)."""
    lo, hi, _bed = temps(entry["type"], info.get("temp_min"), info.get("temp_max"))
    if index == 254:
        ams_id, tray_id = 255, 254
    else:
        ams_id, tray_id = index // 4, index % 4
    idx = info.get("bambu_id") or BAMBU_GENERIC.get(base_material(entry["type"]), "GFL99")
    return {
        "print": {
            "sequence_id": seq,
            "command": "ams_filament_setting",
            "ams_id": ams_id,
            "tray_id": tray_id,
            "tray_info_idx": idx,
            "tray_type": entry["type"],
            "tray_color": entry["color"].lstrip("#").upper()[:6] + "FF",
            "nozzle_temp_min": lo,
            "nozzle_temp_max": hi,
            "setting_id": "",
        }
    }


def u1_body(index: int, entry: dict, info: dict) -> dict:
    """Body for `POST /printer/filament_detect/set` (U1 with the extended firmware), the same as setting it on
    the printer's screen."""
    lo, hi, bed = temps(entry["type"], info.get("temp_min"), info.get("temp_max"))
    return {
        "channel": index,
        "info": {
            "VENDOR": (entry.get("vendor") or "Generic")[:32],
            "MAIN_TYPE": entry["type"].upper(),
            "SUB_TYPE": (entry.get("sub_type") or "Basic")[:32],
            "RGB_1": int(entry["color"].lstrip("#")[:6], 16),
            "ALPHA": 255,
            "HOTEND_MIN_TEMP": lo,
            "HOTEND_MAX_TEMP": hi,
            "BED_TEMP": bed,
        },
    }
