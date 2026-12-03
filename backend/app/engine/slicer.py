"""Slicen mit der Orca-CLI (Snapmaker Orca) als Unterprozess.

Höchstens `SLICE_PARALLEL` Aufträge gleichzeitig. Jeder Auftrag hat einen eigenen Arbeitsordner mit
den flachen Profilen, dem Log und dem Ergebnis:
- Klipper (U1): `print.gcode` mit Vorschaubildern im Kopf
- Bambu: `print.gcode.3mf` mit `Metadata/plate_N.png`
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import time
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path

from .. import config
from . import catalog, files3d, gcode, nozzle, scene
from .profiles import Library, ProfileError

log = logging.getLogger("plateful.slicer")

_library: Library | None = None
_sem: asyncio.Semaphore | None = None


def library() -> Library:
    global _library
    if _library is None:
        _library = Library(config.ORCA_PROFILES)
    return _library


def semaphore() -> asyncio.Semaphore:
    global _sem
    if _sem is None:
        _sem = asyncio.Semaphore(config.SLICE_PARALLEL)
    return _sem


def engine_info() -> dict:
    return {"available": Path(config.ORCA_BIN).exists() and Path(config.ORCA_PROFILES).is_dir(),
            "version": config.ORCA_VERSION}


class SliceError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass
class SliceJob:
    source: Path                 # Originaldatei (STL, 3MF, …)
    source_name: str             # Name, wie der Nutzer ihn kennt
    model_id: str                # Druckermodell (catalog.MODELS)
    workdir: Path
    plate: int = 1               # bei 3MF: Platte (1-basiert)
    basic: dict = field(default_factory=dict)
    advanced: dict = field(default_factory=dict)  # geprüft mit catalog.clean_advanced
    plate_type: str = "textured"
    filaments: list[str] = field(default_factory=list)   # Filamentprofil je Filament des Modells
    # eigene Profile (userprofiles.resolve), schon flach: ersetzen Prozess bzw. Filament n
    process_profile: dict | None = None
    filament_data: list[dict | None] = field(default_factory=list)
    use_creator: bool = False    # 3MF: Prozess und Filamente aus der Datei nehmen
    creator_foreign: bool = False  # … die aber für einen anderen Drucker sind: nur die Form-Einstellungen
    thumbnail: bytes | None = None  # PNG aus der WebApp
    edit: list[dict] | None = None  # Bearbeitung in 3D (scene.clean_edit); dann ist das Ergebnis Platte 1
    paint: dict | None = None       # Malerei (scene.clean_paint); STL/OBJ nur mit edit
    colors: list[str] = field(default_factory=list)  # Farbe je Filament (#RRGGBB), für STL/OBJ
    parts: dict | None = None       # Teile und Höhenbereiche je Quelle (scene.clean_parts), nur mit edit
    mixes: str = ""                 # Mischfarben als mixed_filament_definitions (scene.clean_mixes)
    base_extruder: int | None = None  # ganzes Modell in diesem Filament (auch Mischung), nur mit edit
    process_name: str | None = None  # Orca process profile picked by the user instead of the quality
    nozzle_type: str | None = None  # brass / stainless_steel / hardened_steel (engine/nozzle.py), None = profile


_HEX = re.compile(r"#[0-9A-Fa-f]{6}")
# Orca: „gcode path conflicts found between WipeTower and BAG 2.stl“
_CONFLICT = re.compile(r"gcode path conflicts found between [^\n]*")


def _write_json(path: Path, data: dict) -> str:
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return str(path)


# Some vendor profiles (Prusa) write these as a one-item list. The CLI wants text, else it reads them as empty
# and every compatible_printers_condition on printer_notes fails ("process not compatible with printer").
TEXT_KEYS = ("printer_notes", "print_settings_id", "printer_settings_id", "printer_model", "printer_variant")


def _text_keys(d: dict) -> None:
    for k in TEXT_KEYS:
        if isinstance(d.get(k), list):
            d[k] = "\n".join(str(x) for x in d[k])


def _pin_compatible(machine: dict, profiles: list[dict]) -> None:
    """Plateful has already checked that these profiles fit (engine/machines.py). The CLI only accepts a
    profile whose compatible_printers names the printer; it doesn't evaluate compatible_printers_condition
    (e.g. Prusa's printer_notes=~/.*MK4S.*/), so name the printer explicitly."""
    name = machine.get("name")
    if not name:
        return
    for p in profiles:
        cp = p.get("compatible_printers") or []
        if name not in cp:
            p["compatible_printers"] = [*cp, name]
            p["compatible_printers_condition"] = ""


def _first(v):
    return v[0] if isinstance(v, list) and v else v


def _nearest_process(lib, m: dict, layer_height) -> dict:
    """Prozessprofil des Druckers, dessen Schichthöhe am nächsten an layer_height liegt (sonst „standard“)."""
    try:
        want = float(_first(layer_height))
    except (TypeError, ValueError):
        want = None
    best = None
    for name in dict.fromkeys([m["quality"]["standard"], *m["quality"].values()]):
        try:
            p = lib.flat("process", name, m["vendor"])
        except ProfileError:
            continue
        if want is None:
            return p
        try:
            d = abs(float(_first(p.get("layer_height"))) - want)
        except (TypeError, ValueError):
            continue
        if best is None or d < best[0]:
            best = (d, p)
    if best is None:
        raise SliceError("profile_missing", m["machine"])
    return best[1]


def build_command(job: SliceJob) -> list[str]:
    lib = library()
    m = catalog.model(job.model_id)
    w = job.workdir
    ext = job.source.suffix.lower()
    try:
        machine = (json.loads(json.dumps(m["machine_flat"])) if m.get("machine_flat")
                   else lib.flat("machine", m["machine"], m["vendor"]))
    except ProfileError as e:
        raise SliceError("profile_missing", str(e)) from None
    nozzle.apply(machine, job.nozzle_type)
    _text_keys(machine)
    machine_p = _write_json(w / "machine.json", machine)
    overrides = catalog.basic_overrides(job.basic, job.plate_type)
    fils: list[dict] = []

    if ext == ".3mf":
        inp = w / ("input" + ext)
        project = None
        if job.use_creator and not job.creator_foreign:
            # Projektwerte der 3MF sind flach: Prozess- und Filamentwerte stehen im selben Dict
            project = {"curr_bed_type": overrides["curr_bed_type"]}
            if job.mixes:
                project["mixed_filament_definitions"] = job.mixes
            if job.advanced:
                orig = files3d.project_values(job.source)
                cfg = {**orig, "curr_bed_type": overrides["curr_bed_type"]}
                catalog.apply_advanced(job.advanced, job.plate_type, cfg, [cfg])
                project.update({k: v for k, v in cfg.items() if orig.get(k) != v})
        grow = None
        if scene.paint_colors(job.paint) > 1:
            # neue gemalte Farben über die des Projekts hinaus: Projekt erweitern, sonst verwirft Orca sie
            try:
                fil_keys = set(lib.flat("filament", (job.filaments or ["Generic PLA"])[0]))
            except ProfileError:
                fil_keys = set()
            skip = ({k for k in machine if not k.startswith("filament_")} - fil_keys) | {"printable_area", "bed_exclude_area"}
            grow = (scene.paint_colors(job.paint), skip, fil_keys, list(job.colors))
        files3d.prepare_project(job.source, inp, project, grow)
        if job.edit:
            edit = job.edit
            # Projekt für ein anderes Bett (z. B. X1 auf dem U1): Orca verschiebt beim Laden selbst um den halben
            # Größenunterschied (relativ zur Bettmitte gleich). Die WebApp schickt die Lagen schon in Koordinaten
            # des gewählten Druckers (ModelView), also hier zurückrechnen, sonst verschiebt Orca doppelt.
            old = scene.project_bed(inp)
            if old and machine.get("printable_area"):
                new = scene.bed_size(machine)
                dx, dy = (new[0] - old[0]) / 2, (new[1] - old[1]) / 2
                if abs(dx) > 0.001 or abs(dy) > 0.001:
                    edit = scene.shift_edit(edit, -dx, -dy)
            prepared = w / "prepared.3mf"
            inp.replace(prepared)
            scene.edit_project(prepared, inp, edit)
            prepared.unlink()
            if job.base_extruder:
                inp.replace(prepared)
                scene.set_object_extruder(prepared, inp, job.base_extruder)
                prepared.unlink()
            if job.parts:
                inp.replace(prepared)
                scene.parts_project(prepared, inp, job.parts, scene.source_objects(job.source))
                prepared.unlink()
        if job.paint:
            prepared = w / "prepared.3mf"
            inp.replace(prepared)
            try:
                scene.paint_project(prepared, inp, job.paint)
            except scene.EditError as e:
                raise SliceError(str(e)) from None
            prepared.unlink()
    elif job.edit:
        inp = w / (files3d.safe_stem(job.source_name) + ".3mf")
        try:
            scene.write_mesh_3mf(job.source, inp, job.edit, Path(job.source_name).stem, (job.paint or {}).get("mesh"),
                                 job.parts, job.base_extruder or 1)
        except scene.EditError as e:
            raise SliceError(str(e)) from None
    else:
        inp = w / (files3d.safe_stem(job.source_name) + ext)
        if not inp.exists():
            try:
                os.link(job.source, inp)
            except OSError:
                shutil.copyfile(job.source, inp)

    # Immer alle Platten: `--slice N` (eine Platte) bricht in Snapmaker Orca 2.4.1 mit „file is empty“ ab.
    # Die gewünschte Platte wird danach aus dem Ergebnis genommen. Scheitert nur eine andere Platte,
    # versucht run() die gewünschte allein.
    cmd = [*config.ORCA_PREFIX, config.ORCA_BIN, "--slice", "0",
           "--outputdir", str(w), "--export-3mf", "result.gcode.3mf"]
    if ext == ".3mf":
        cmd.append("--allow-newer-file")
    if job.edit:
        cmd += ["--arrange", "0", "--orient", "0", "--ensure-on-bed"]
    elif ext != ".3mf":
        cmd += ["--orient", "1", "--arrange", "1"]

    design = job.use_creator and job.creator_foreign and ext == ".3mf"
    if job.use_creator and ext == ".3mf" and not design:
        cmd += ["--load-settings", machine_p]
    else:
        if design:
            # Einstellungen eines anderen Druckers: Prozess des eigenen Druckers mit passender Schichthöhe,
            # darauf nur die Form-Einstellungen der Datei
            project = files3d.project_values(job.source)
            process = _nearest_process(lib, m, project.get("layer_height"))
            process["curr_bed_type"] = overrides["curr_bed_type"]
            for k in catalog.DESIGN_KEYS:
                # -1 heißt bei Bambu „automatisch“, Orca lehnt es ab: dann bleibt der Wert des Profils
                if k in project and str(_first(project[k])) != "-1":
                    process[k] = project[k]
        else:
            quality = job.basic.get("quality", "standard")
            if job.process_profile:
                process = json.loads(json.dumps(job.process_profile))
            elif job.process_name:
                try:
                    process = lib.flat("process", job.process_name, m["vendor"])
                except ProfileError as e:
                    raise SliceError("profile_missing", str(e)) from None
            else:
                try:
                    process = lib.flat("process", m["quality"][quality], m["vendor"])
                except ProfileError as e:
                    raise SliceError("profile_missing", str(e)) from None
            process.update(overrides)
        if job.mixes:
            process["mixed_filament_definitions"] = job.mixes
        # erzwungene Stützen gemalt, Stützen aber aus: nur die markierten Stellen stützen
        if job.basic.get("supports", "off") == "off" and scene.paint_enforces_supports(job.paint):
            process["enable_support"] = "1"
            process["support_type"] = "tree(manual)"
            process["support_on_build_plate_only"] = "0"
        fils.clear()
        for i, name in enumerate(job.filaments or ["Generic PLA"]):
            own = job.filament_data[i] if i < len(job.filament_data) else None
            if own:
                fils.append(json.loads(json.dumps(own)))
                continue
            try:
                fils.append(lib.flat("filament", name))
            except ProfileError as e:
                raise SliceError("profile_missing", str(e)) from None
        catalog.apply_advanced(job.advanced, job.plate_type, process, fils)
        if ext != ".3mf" and len(fils) > 1:
            # Ohne Projekt nimmt Orca die Zahl der Filamente aus filament_colour; mit nur einer Farbe
            # verwirft es gemalte Flächen in Filament 2+ (geprüft mit Snapmaker Orca 2.4.1)
            cols = [c if _HEX.fullmatch(c or "") else (fd.get("filament_colour") or ["#FFFFFF"])[0]
                    for c, fd in zip(job.colors + [""] * len(fils), fils)]
            process["filament_colour"] = cols
        if m.get("generic"):
            _pin_compatible(machine, [process, *fils])
        process_p = _write_json(w / "process.json", process)
        fil_paths = [_write_json(w / f"filament_{i + 1}.json", fd) for i, fd in enumerate(fils)]
        cmd += ["--load-settings", f"{machine_p};{process_p}", "--load-filaments", ";".join(fil_paths)]
    cmd.append(str(inp))
    _nozzle_check(lib, job, machine, fils)
    return cmd


def _nozzle_check(lib, job: SliceJob, machine: dict, fils: list[dict]) -> None:
    """Filaments the nozzle is too soft for (carbon/glass fibre on brass): kept for collect()."""
    if not fils:  # project settings from the 3MF: look at the chosen filament profiles
        for i, name in enumerate(job.filaments):
            own = job.filament_data[i] if i < len(job.filament_data) else None
            try:
                fils.append(own or lib.flat("filament", name))
            except ProfileError:
                fils.append({})
    bad = nozzle.abrasive(fils, machine, job.nozzle_type)
    p = job.workdir / "nozzle_warning.json"
    if bad:
        _write_json(p, {"filaments": bad, "hrc": nozzle.machine_hrc(machine, job.nozzle_type)})
    else:
        p.unlink(missing_ok=True)


def collect_other(job: SliceJob, plate: int, workdir: Path) -> dict:
    """Weitere Platte aus demselben Orca-Lauf als eigenes Ergebnis (eigener Ordner)."""
    workdir.mkdir(parents=True, exist_ok=True)
    for name in ("result.gcode.3mf", f"plate_{plate}.gcode", "nozzle_warning.json"):
        src, dst = job.workdir / name, workdir / name
        if src.exists() and not dst.exists():
            try:
                os.link(src, dst)
            except OSError:
                shutil.copyfile(src, dst)
    other = replace(job, plate=plate, workdir=workdir, thumbnail=None)
    return collect(other, 0, "", 0)


async def run(job: SliceJob, on_state=None, runner=None) -> dict:
    """Slicen. Liefert Ergebnis-Infos (Zeit, Gramm, Datei); wirft SliceError.
    runner: statt Orca hier auf dem Server einen anderen Ausführer nehmen (engine/device.py: auf dem Gerät des
    Nutzers). Er bekommt Auftrag und Befehl und liefert (Exit-Code, Log, letzter Befehl, Sekunden)."""
    if runner is None and not Path(config.ORCA_BIN).exists():
        raise SliceError("engine_missing", config.ORCA_BIN)
    job.workdir.mkdir(parents=True, exist_ok=True)
    cmd = build_command(job)
    (job.workdir / "command.txt").write_text(" ".join(cmd), encoding="utf-8")
    if runner is not None:
        code, logtext, cmd, secs = await runner(job, cmd)
    else:
        async with semaphore():
            if on_state:
                await on_state("slicing")
            t0 = time.monotonic()
            code, logtext, cmd = await execute(cmd, job.workdir, job.plate)
            secs = round(time.monotonic() - t0, 1)
    (job.workdir / "command.txt").write_text(" ".join(cmd), encoding="utf-8")
    (job.workdir / "slice.log").write_text(logtext, encoding="utf-8")
    return _collect(job, code, logtext, secs)


async def execute(cmd: list[str], workdir: Path, plate: int) -> tuple[int | None, str, list[str]]:
    """Orca laufen lassen, bei bekannten Fehlern angepasst noch einmal. Auch auf dem Gerät (engine/device.py)."""
    inp = Path(cmd[-1])
    clamped = single = False
    while True:
        code, logtext = await _orca(cmd, workdir)
        if code == 0 or (workdir / "result.gcode.3mf").exists():
            break
        # Projektwerte außerhalb des Bereichs (Bambu Studio: -1 = „automatisch“): angleichen, noch einmal
        if not clamped and inp.suffix.lower() == ".3mf" and inp.parent == workdir:
            clamped = True
            fixed = files3d.clamp_project(inp, files3d.range_errors(logtext))
            if fixed:
                log.info("Projektwerte angeglichen: %s", ", ".join(fixed))
                _retry(workdir, logtext, "range")
                continue
        # Eine andere Platte ist gescheitert (z. B. Reinigungsturm im Weg), die gewünschte lief durch:
        # nur sie slicen
        i = cmd.index("--slice") + 1  # vor Orca kann ein Loader stehen (ORCA_PREFIX, Android)
        if not single and cmd[i] == "0" and (workdir / f"plate_{plate}.gcode").exists():
            single = True
            log.info("Andere Platte gescheitert, slice nur Platte %s", plate)
            _retry(workdir, logtext, "all")
            cmd = [*cmd[:i], str(plate), *cmd[i + 1:]]
            continue
        break
    return code, logtext, cmd


def _retry(workdir: Path, logtext: str, tag: str) -> None:
    """Vor einem zweiten Lauf: Log des ersten aufheben, Reste entfernen."""
    (workdir / f"slice.{tag}.log").write_text(logtext, encoding="utf-8")
    (workdir / "result.json").unlink(missing_ok=True)
    for p in workdir.glob("plate_*.gcode"):
        p.unlink()


async def _orca(cmd: list[str], workdir: Path) -> tuple[int | None, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd, cwd=str(workdir), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        env={**os.environ, "HOME": str(workdir)})
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=config.SLICE_TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise SliceError("slice_timeout") from None
    except asyncio.CancelledError:
        proc.kill()
        await proc.wait()
        raise
    return proc.returncode, out.decode(errors="ignore")


def _engine_error(job: SliceJob, logtext: str) -> str:
    rj = job.workdir / "result.json"
    if rj.exists():
        try:
            d = json.loads(rj.read_text())
            if d.get("error_string"):
                return str(d["error_string"])
        except ValueError:
            pass
    lines = [l for l in logtext.splitlines() if "error" in l.lower() and "voronoi" not in l.lower()
             and "run found error" not in l.lower()]  # the CLI's closing line says nothing
    return lines[-1][-300:] if lines else ""


def _collect(job: SliceJob, code: int | None, logtext: str, secs: float) -> dict:
    return collect(job, code, logtext, secs)


def collect(job: SliceJob, code: int | None = 0, logtext: str = "", secs: float = 0) -> dict:
    res3mf = job.workdir / "result.gcode.3mf"
    if not res3mf.exists():
        detail = _engine_error(job, logtext)
        low = detail.lower()
        if "outside" in low or "out of" in low or "exceed" in low or "inside the print volume" in low:
            raise SliceError("too_big", detail)
        if "empty" in low or "nothing to be sliced" in low:
            raise SliceError("nothing_to_slice", detail)
        m = _CONFLICT.search(logtext)
        if m:
            raise SliceError("tower_conflict", m[0])
        raise SliceError("slice_failed", detail or f"Exit {code}")
    m = catalog.model(job.model_id)
    with zipfile.ZipFile(res3mf) as z:
        gnames = sorted(n for n in z.namelist() if n.startswith("Metadata/plate_") and n.endswith(".gcode"))
        if not gnames:
            raise SliceError("slice_failed", "kein G-Code im Ergebnis")
        gname = f"Metadata/plate_{job.plate}.gcode" if f"Metadata/plate_{job.plate}.gcode" in gnames else gnames[0]
        data = z.read(gname)
        plate_no = int(gname.split("_")[-1].split(".")[0])
        plate_png = z.read(f"Metadata/plate_{plate_no}.png") if f"Metadata/plate_{plate_no}.png" in z.namelist() else None
    st = gcode.stats_from_bytes(data)
    n_fil = len(job.filaments) if job.filaments else len(st.get("grams") or [1])
    used = gcode.used_filaments(data, max(n_fil, 1))
    thumb = job.thumbnail or plate_png
    if not thumb and job.source.suffix.lower() == ".3mf":
        thumb = files3d.plate_thumbnail(job.source, job.plate)
    if m["output"] == "gcode":
        pngs = [thumb] if thumb else [gcode.solid_png(300, 300)]
        out = job.workdir / "print.gcode"
        out.write_bytes(gcode.insert_thumbnails(data, pngs))
    else:
        out = job.workdir / "print.gcode.3mf"
        replace = {}
        if thumb:
            replace[f"Metadata/plate_{plate_no}.png"] = thumb
        gcode.rewrite_3mf(res3mf, out, replace)
    if thumb:
        (job.workdir / "thumb.png").write_bytes(thumb)
    return {
        "seconds": st.get("seconds"),
        "grams": st.get("grams") or [],
        "grams_total": st.get("grams_total"),
        "layers": st.get("layers"),
        "height": st.get("height"),
        "used_filaments": used,
        "filament_types": st.get("filament_type"),
        "filament_colours": st.get("filament_colour"),
        "bed_type": st.get("bed_type"),
        "plate": plate_no,
        "gcode_name": gname,
        "output": out.name,
        "slice_seconds": secs,
        "has_thumbnail": bool(thumb),
        **_warnings(job),
    }


def _warnings(job: SliceJob) -> dict:
    p = job.workdir / "nozzle_warning.json"
    if not p.exists():
        return {}
    try:
        return {"warnings": [{"code": "nozzle_too_soft", **json.loads(p.read_text(encoding="utf-8"))}]}
    except (OSError, ValueError):
        return {}
