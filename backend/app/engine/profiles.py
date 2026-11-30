"""Slicer-Profile aus dem Profilordner der Engine (Snapmaker Orca) lesen und flach machen.

Die CLI braucht flache Profile: Plateful löst `inherits` selbst auf (zuerst beim Hersteller,
dann bei allen anderen, z. B. OrcaFilamentLibrary), entfernt das UTF-8-BOM einiger Dateien
und räumt Einträge weg, an denen die CLI abstürzt (siehe PLAN, M0-Ergebnisse).
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

KINDS = ("machine", "process", "filament")

# Einträge, die die CLI nicht verträgt: `wipe_tower_filament` im U1-Prozess lässt sie abstürzen,
# Bambu-Studio-Werte `*_filament = 0` („Standard“) kennt Orca nicht.
DROP_KEYS = {"wipe_tower_filament"}
FILAMENT_INDEX_KEYS = ("solid_infill_filament", "sparse_infill_filament", "wall_filament",
                       "support_filament", "support_interface_filament")


class ProfileError(Exception):
    pass


class Library:
    """Alle Profile eines Profilordners, nach Art und Name. Wird beim ersten Zugriff eingelesen."""

    def __init__(self, root: str | os.PathLike) -> None:
        self.root = Path(root)
        self._lock = threading.Lock()
        self._index: dict[str, dict[str, tuple[str, dict]]] | None = None
        self._flat: dict[tuple[str, str, str], dict] = {}

    # --- Einlesen ------------------------------------------------------------
    def _load(self) -> dict[str, dict[str, tuple[str, dict]]]:
        if self._index is None:
            with self._lock:
                if self._index is None:
                    idx: dict[str, dict[str, tuple[str, dict]]] = {k: {} for k in KINDS}
                    if not self.root.is_dir():
                        raise ProfileError(f"Profilordner fehlt: {self.root}")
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
                                    # Hersteller-eigene Einträge haben Vorrang (erster gewinnt je Hersteller)
                                    idx[kind].setdefault(f"{vendor}\0{name}", (vendor, d))
                                    idx[kind].setdefault(f"{vendor}\0{f[:-5]}", (vendor, d))
                                    idx[kind].setdefault(name, (vendor, d))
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
            if "\0" in key:
                continue
            if vendor and v != vendor:
                continue
            if instantiable and str(d.get("instantiation", "true")) != "true":
                continue
            out.append(key)
        return sorted(set(out))

    # --- Auflösen ------------------------------------------------------------
    def flat(self, kind: str, name: str, vendor: str | None = None) -> dict:
        key = (kind, name, vendor or "")
        if key not in self._flat:
            def resolve(n: str, chain: list[str]) -> dict:
                if n in chain:
                    raise ProfileError(f"Ringverweis in Profilen: {' → '.join(chain + [n])}")
                hit = self.raw(kind, n, vendor)
                if hit is None:
                    raise ProfileError(f"Profil fehlt: {kind}/{n}")
                _, d = hit
                base = resolve(d["inherits"], chain + [n]) if d.get("inherits") else {}
                base.update(d)
                return base

            d = resolve(name, [])
            d.pop("inherits", None)
            for k in DROP_KEYS:
                d.pop(k, None)
            d["name"] = name
            d["from"] = "system"
            d["instantiation"] = "true"
            self._flat[key] = d
        return json.loads(json.dumps(self._flat[key]))  # Kopie, Aufrufer dürfen ändern

    def compatible(self, kind: str, printer: str) -> list[str]:
        """Instanziierbare Profile, die für den Drucker freigegeben sind."""
        out = []
        for name in self.names(kind):
            _, d = self.raw(kind, name)
            cp = d.get("compatible_printers")
            if cp and printer in cp:
                out.append(name)
        return out


def first_value(v):
    """Profilwerte sind oft Listen mit einem Eintrag je Extruder/Filament."""
    if isinstance(v, list):
        return v[0] if v else None
    return v
