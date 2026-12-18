#!/usr/bin/env python3
"""build-hms.py <out folder> [--src <folder>]

Builds the HMS texts Plateful shows for Bambu printer messages ("What does this message mean?").
Source: the HMS files Bambu Studio ships in resources/hms (AGPL-3.0, like Plateful, see THIRD_PARTY.md),
at a fixed commit. Only the message texts are kept, in German and English, one compact file per language:

    {"source": {...}, "base": {"hms": {code: text}, "error": {code: text}},
     "types": {"<serial prefix>": {"hms": {code: text}, "error": {code: text}}}}

"base" holds every code once (texts of the first type in ORDER that knows it), "types" only the texts a
model words differently. Bambu Studio ships files for the newer models only; X1/P1/A1 use "base"
(P2S first: closest to them, the codes are the same).

Without --src the files are downloaded from GitHub. Nothing is sent to a printer.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

REPO = "bambulab/BambuStudio"
COMMIT = "d743026f397162a3a755b0018dd249b0f485c96b"  # 2026-11-23, HMS ver 202611112031
LANGS = ("de", "en")
# serial prefix of the model (first three characters of the serial), P2S first
ORDER = ("22E", "20P", "093", "094", "239", "31B", "26A", "32X", "331")


def _load(src: Path | None, name: str) -> dict | None:
    if src is not None:
        f = src / name
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    url = f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/resources/hms/{name}"
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def _texts(doc: dict, lang: str) -> dict:
    data = doc.get("data") or {}
    out = {}
    for part in ("hms", "error"):
        items = (data.get(f"device_{part}") or {}).get(lang) or []
        out[part] = {
            str(i["ecode"]).upper(): " ".join(str(i["intro"]).split())
            for i in items
            if i.get("ecode") and str(i.get("intro") or "").strip()
        }
    return out


def build(lang: str, src: Path | None) -> dict:
    per_type = {}
    for t in ORDER:
        doc = _load(src, f"hms_{lang}_{t}.json")
        if doc:
            per_type[t] = _texts(doc, lang)
    if not per_type:
        raise SystemExit(f"no HMS files for '{lang}'")
    base = {"hms": {}, "error": {}}
    for t in ORDER:
        for part in base:
            for code, text in per_type.get(t, {}).get(part, {}).items():
                base[part].setdefault(code, text)
    types = {}
    for t, texts in per_type.items():
        diff = {part: {c: x for c, x in texts[part].items() if base[part].get(c) != x} for part in base}
        types[t] = {k: v for k, v in diff.items() if v}
    return {
        "source": {"repo": REPO, "commit": COMMIT, "license": "AGPL-3.0", "lang": lang},
        "base": base,
        "types": types,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--src", type=Path, help="folder with hms_<lang>_<type>.json instead of downloading")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    for lang in LANGS:
        d = build(lang, a.src)
        f = a.out / f"hms_{lang}.json"
        f.write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"{f}: {len(d['base']['hms'])} HMS, {len(d['base']['error'])} print errors, {f.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
