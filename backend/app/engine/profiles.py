"""Read slicer profiles from the engine's profile folder (Snapmaker Orca) and flatten them.

The CLI needs flat profiles: Plateful resolves `inherits` itself (first in the vendor,
then in all others, e.g. OrcaFilamentLibrary), removes the UTF-8 BOM of some files
and clears entries the CLI crashes on (see PLAN, M0 results).
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

KINDS = ("machine", "process", "filament")

# Entries the CLI can't handle: `wipe_tower_filament` in the U1 process makes it crash,
# Orca doesn't know the Bambu Studio values `*_filament = 0` ("default").
DROP_KEYS = {"wipe_tower_filament"}
FILAMENT_INDEX_KEYS = ("solid_infill_filament", "sparse_infill_filament", "wall_filament",
                       "support_filament", "support_interface_filament")


class ProfileError(Exception):
    pass


class Library:
    """All profiles of a profile folder, by kind and name. Read on first access."""

    def __init__(self, root: str | os.PathLike) -> None:
        self.root = Path(root)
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
                    for vendor in sorted(os.listdir(self.root)):
                        vdir = self.root / vendor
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
                                    # The vendor's own entries take precedence (first one wins per vendor)
                                    idx[kind].setdefault(f"{vendor}\0{name}", (vendor, d))
                                    idx[kind].setdefault(f"{vendor}\0{f[:-5]}", (vendor, d))
                                    idx[kind].setdefault(name, (vendor, d))
                                    for old in str(d.get("renamed_from") or "").split(";"):
                                        if old.strip() and old.strip() != name:
                                            old_names.append((kind, vendor, old.strip(), (vendor, d)))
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

    def raw(self, kind: str, name: str, vendor: str | None = None) -> tuple[str, dict] | None:
        idx = self._load()[kind]
        if vendor:
            hit = idx.get(f"{vendor}\0{name}")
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
            def resolve(n: str, chain: list[str]) -> dict:
                if n in chain:
                    raise ProfileError(f"Circular reference in profiles: {' → '.join(chain + [n])}")
                hit = self.raw(kind, n, vendor)
                if hit is None:
                    raise ProfileError(f"Profile missing: {kind}/{n}")
                _, d = hit
                base = resolve(d["inherits"], chain + [n]) if d.get("inherits") else {}
                base.update(d)
                return base

            d = resolve(name, [])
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
            if cp and printer in cp:
                out.append(name)
        return out


def first_value(v):
    """Profile values are often lists with one entry per extruder/filament."""
    if isinstance(v, list):
        return v[0] if v else None
    return v
