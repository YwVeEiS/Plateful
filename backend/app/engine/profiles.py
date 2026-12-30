"""Read slicer profiles from the engine's profile folder (Snapmaker Orca) and flatten them.

The CLI needs flat profiles: Plateful resolves `inherits` itself (like Orca: a parent in the vendor of the
profile that names it, then in OrcaFilamentLibrary, then in any other), removes the UTF-8 BOM of some files
and clears entries the CLI crashes on (see PLAN, M0 results).
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

KINDS = ("machine", "process", "filament")
# The vendor folder with Orca's shared profiles (fdm_filament_pla …, Generic PLA @System …)
SHARED_VENDOR = "OrcaFilamentLibrary"

# Entries the CLI can't handle: `wipe_tower_filament` in the U1 process makes it crash, so does
# `wipe_tower_extruder` (many vendor processes, e.g. every Anycubic one) in Snapmaker Orca 2.4.1 (fixed in
# 2.4.2, still dropped for installs on 2.4.1),
# Orca doesn't know the Bambu Studio values `*_filament = 0` ("default").
DROP_KEYS = {"wipe_tower_filament", "wipe_tower_extruder"}
FILAMENT_INDEX_KEYS = (
    "solid_infill_filament",
    "sparse_infill_filament",
    "wall_filament",
    "support_filament",
    "support_interface_filament",
)


class ProfileError(Exception):
    pass


# What reading a printer/filament/process profile can raise when it is missing or broken: unknown model id
# (KeyError), missing profile folder or reference (ProfileError), unreadable file (OSError) or values of the wrong
# type in the JSON. Callers that fall back to "no profile" catch these, not every Exception.
PROFILE_ERRORS: tuple[type[Exception], ...] = (
    ProfileError,
    KeyError,
    IndexError,
    TypeError,
    ValueError,
    AttributeError,
    OSError,
)


class Library:
    """All profiles of a profile folder, by kind and name. Read on first access.
    extra: a folder with the same layout (vendor/machine/…) whose profiles Plateful ships itself, e.g. a
    printer the engine has no profile for yet. The engine's own profiles win on the same name."""

    def __init__(self, root: str | os.PathLike, extra: str | os.PathLike | None = None) -> None:
        self.root = Path(root)
        self.extra = Path(extra) if extra else None
        self.extra_names: set[str] = set()  # machine names from the extra folder
        self._lock = threading.Lock()
        self._index: dict[str, dict[str, tuple[str, dict]]] | None = None
        self._renamed: dict[str, dict[str, str]] = {k: {} for k in KINDS}
        self._flat: dict[tuple[str, str, str], dict] = {}

    # --- Einlesen ------------------------------------------------------------
    def _load(self) -> dict[str, dict[str, tuple[str, dict]]]:
        if self._index is None:
            with self._lock:
                if self._index is None:
                    idx: dict[str, dict[str, tuple[str, dict]]] = {k: {} for k in KINDS}
                    old_names: list[tuple[str, str, str, tuple[str, dict]]] = []
                    if not self.root.is_dir():
                        raise ProfileError(f"Profile folder missing: {self.root}")
                    self._read(idx, old_names, self.root)
                    if self.extra and self.extra.is_dir():
                        self._read(idx, old_names, self.extra, extra=True)
                    # Profiles Orca renamed (`renamed_from`, e.g. 2.4.2: "Snapmaker PLA Basic @U1" →
                    # "Snapmaker PLA Basic @U1 0.4 nozzle"): names stored in Plateful keep working.
                    # Only where no profile has that name any more.
                    for kind, vendor, old, hit in old_names:
                        if idx[kind].setdefault(f"{vendor}\0{old}", hit) is hit:
                            self._renamed[kind].setdefault(f"{vendor}\0{old}", hit[1].get("name") or old)
                        if idx[kind].setdefault(old, hit) is hit:
                            self._renamed[kind].setdefault(old, hit[1].get("name") or old)
                    self._index = idx
        return self._index

    def _read(
        self, idx: dict[str, dict[str, tuple[str, dict]]], old_names: list, root: Path, extra: bool = False
    ) -> None:
        for vendor in sorted(os.listdir(root)):
            vdir = root / vendor
            if not vdir.is_dir():
                continue
            for kind in KINDS:
                for dp, _, files in os.walk(vdir / kind):
                    for f in sorted(files):
                        if not f.endswith(".json"):
                            continue
                        try:
                            with open(os.path.join(dp, f), encoding="utf-8-sig") as fh:
                                d = json.load(fh)
                        except (OSError, ValueError):
                            continue
                        if not isinstance(d, dict):
                            continue
                        name = d.get("name") or f[:-5]
                        if extra and name in idx[kind]:
                            continue  # the engine has it now: its own profile wins
                        if extra and kind == "machine":
                            self.extra_names.add(name)
                        # The vendor's own entries take precedence (first one wins per vendor)
                        idx[kind].setdefault(f"{vendor}\0{name}", (vendor, d))
                        idx[kind].setdefault(f"{vendor}\0{f[:-5]}", (vendor, d))
                        idx[kind].setdefault(name, (vendor, d))
                        for old in str(d.get("renamed_from") or "").split(";"):
                            if old.strip() and old.strip() != name:
                                old_names.append((kind, vendor, old.strip(), (vendor, d)))

    def printers_for(self, name: str) -> list[str]:
        """Printer names a process or filament profile has to name in compatible_printers for this printer.
        A printer from the extra folder also takes those of the printer it builds on (Kobra S1 Max → S1)."""
        out = [name]
        hit = self.raw("machine", name) if name in self.extra_names else None
        parent = hit[1].get("inherits") if hit else None
        if parent and self.raw("machine", parent):
            out.append(parent)
        return out

    def raw(self, kind: str, name: str, vendor: str | None = None) -> tuple[str, dict] | None:
        idx = self._load()[kind]
        if vendor:
            # the vendor's own profile, else Orca's shared library (where vendors' filaments build on), else any
            hit = idx.get(f"{vendor}\0{name}") or idx.get(f"{SHARED_VENDOR}\0{name}")
            if hit:
                return hit
        return idx.get(name)

    def names(self, kind: str, vendor: str | None = None, instantiable: bool = True) -> list[str]:
        out = []
        for key, (v, d) in self._load()[kind].items():
            if "\0" in key or key in self._renamed[kind]:
                continue
            if vendor and v != vendor:
                continue
            if instantiable and str(d.get("instantiation", "true")) != "true":
                continue
            out.append(key)
        return sorted(set(out))

    def current(self, kind: str, name: str, vendor: str | None = None) -> str:
        """The name a profile has now: an old name of a renamed profile gives the new one, otherwise `name`."""
        self._load()
        ren = self._renamed[kind]
        return (vendor and ren.get(f"{vendor}\0{name}")) or ren.get(name) or name

    # --- Resolving ------------------------------------------------------------
    def flat(self, kind: str, name: str, vendor: str | None = None) -> dict:
        key = (kind, name, vendor or "")
        if key not in self._flat:

            def resolve(n: str, chain: list[str], v: str | None) -> dict:
                if n in chain:
                    raise ProfileError(f"Circular reference in profiles: {' → '.join(chain + [n])}")
                hit = self.raw(kind, n, v)
                if hit is None:
                    raise ProfileError(f"Profile missing: {kind}/{n}")
                # A parent is looked up in the vendor of the profile that names it, like Orca does: base names
                # such as fdm_filament_common exist in many vendors, and without this the alphabetically first
                # one (Afinia) won, so "Bambu PETG HF @BBL X1C" lost its SuperTack bed temperature and read "PET".
                hv, d = hit
                base = resolve(d["inherits"], chain + [n], hv) if d.get("inherits") else {}
                base.update(d)
                return base

            d = resolve(name, [], vendor)
            d.pop("inherits", None)
            for k in DROP_KEYS:
                d.pop(k, None)
            d["name"] = self.current(kind, name, vendor)
            d["from"] = "system"
            d["instantiation"] = "true"
            self._flat[key] = d
        return json.loads(json.dumps(self._flat[key]))  # copy, callers may change it

    def compatible(self, kind: str, printer: str) -> list[str]:
        """Instantiable profiles that are allowed for the printer."""
        out = []
        for name in self.names(kind):
            _, d = self.raw(kind, name)
            cp = d.get("compatible_printers")
            if cp and any(p in cp for p in self.printers_for(printer)):
                out.append(name)
        return out


def first_value(v):
    """Profile values are often lists with one entry per extruder/filament."""
    if isinstance(v, list):
        return v[0] if v else None
    return v
