# Third-party components

Plateful itself is licensed under the **GNU Affero General Public License v3.0** (`LICENSE`).
It uses the following components, each under its own license.

## Backend image

| Component | License | Note |
|---|---|---|
| [Snapmaker Orca](https://github.com/Snapmaker/OrcaSlicer) (OrcaSlicer, based on Bambu Studio / PrusaSlicer) | AGPL-3.0 | Slicing engine, unmodified AppImage, run as a separate program |
| Printer and filament profiles from Orca | AGPL-3.0 | read from the AppImage |
| Test models from Orca (`resources/handy_models`) | see below | read from the Orca installation, not part of Plateful |
| HMS message texts from [Bambu Studio](https://github.com/bambulab/BambuStudio) (`resources/hms`, German and English) | AGPL-3.0 | explain Bambu printer messages; downloaded at a fixed commit when the image is built (`backend/docker/build-hms.py`), only the texts, compacted |
| Ubuntu 24.04, Python, ffmpeg | various (GPL/LGPL and others) | Ubuntu packages |
| FastAPI | MIT | |
| Uvicorn | BSD-3-Clause | |
| websockets | BSD-3-Clause | |
| argon2-cffi | MIT | |
| python-multipart | Apache-2.0 | |
| HTTPX | BSD-3-Clause | |
| Eclipse Paho MQTT | EPL-2.0 / EDL-1.0 | |
| pywebpush | MPL-2.0 | |

## Web app

| Component | License | Note |
|---|---|---|
| Svelte | MIT | |
| three.js (with fflate and earcut from `examples/`) | MIT (fflate MIT, earcut ISC) | 3D view, loading STL/3MF/OBJ, cutting |
| Droid Sans Bold (from three.js) | Apache-2.0 | font for text parts |
| Inter (Fontsource) | SIL Open Font License 1.1 | interface font |

## Apps

| Component | License | Note |
|---|---|---|
| Tauri 2 | MIT / Apache-2.0 | desktop app |
| Python and the backend packages listed above | PSF and the licenses above | bundled with PyInstaller (GPL-2.0 with bootloader exception) in the Mac app, and in the Android app |
| Snapmaker Orca for aarch64 (Snapmaker Flatpak) | AGPL-3.0 | Android app, unmodified binary |
| GNU C Library (glibc) | LGPL-2.1+ | Android app; two system calls patched by `apps/android/runtime/patch_glibc.py` |
| Libraries from the GNOME runtime (Flathub) | various (LGPL/GPL/MIT and others) | Android app, needed by Orca; unused ones replaced by stubs (`apps/android/runtime/stub_libs.py`) |
| Python 3.12 and packages from Ubuntu 24.04 / PyPI | PSF and various | Android app |

`apps/android/runtime/` contains the scripts that download and assemble these components, including their
checksums.

## Optional, as separate containers

| Component | License | Note |
|---|---|---|
| [Obico ML API](https://github.com/TheSpaghettiDetective/obico-server) | AGPL-3.0 | failure detection, not part of Plateful |
| [Spoolman](https://github.com/Donkie/Spoolman) | MIT | spool management, not part of Plateful |

## Protocol knowledge

| Source | License | Note |
|---|---|---|
| [anycubic_ha_local](https://github.com/chrisfore/anycubic_ha_local) | AGPL-3.0 | Anycubic LAN Mode: handshake, MQTT topics and messages, upload and print start, as documented in its `research/PROTOCOL-VALIDATED.md`; Plateful's `backend/app/printers/anycubic.py` follows this flow (own code) |
| [anycubic-lan](https://github.com/Nino6689/anycubic-lan) (PyPI `anycubic-lan`) | MIT | protocol notes (`docs/PROTOCOL.md`): print start from the printer's storage, ACE slots, report shapes |

Bambu Lab, Snapmaker, Anycubic, Printables, MakerWorld and Thingiverse are trademarks of their respective owners. Plateful is
not affiliated with any of these companies.

## Test models

"Print a test model" offers the models that ship with Orca. Plateful reads them from the Orca installation (in the
Android app they are copied from Orca's Flatpak into the app) and does not change them; the preview images are
rendered by the backend.

The group "For learning" (Benchy, Orca Cube, Voron Design Cube, Orca Tolerance Test, Orca String Hell) uses only
models of this list with a known free licence; the texts about what to watch for are Plateful's own.

| Model | Source | License |
|---|---|---|
| 3DBenchy | Creative Tools | CC0 1.0 (since 2025, CC BY-ND 4.0 before) |
| Orca Cube, Orca Tolerance Test, Orca String Hell | OrcaSlicer | AGPL-3.0 (OrcaSlicer repository) |
| Voron Design Cube v7 | Voron Design | GPL-3.0 |
| Stanford Bunny | Stanford 3D Scanning Repository | credit the Stanford Computer Graphics Laboratory, see the repository's terms |
| Ultimate Test Block (`ksr_fdmtest_v4`) | Kickstarter | not stated |
