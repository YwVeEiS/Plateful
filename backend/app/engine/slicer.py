"""Slicing with the Orca CLI (Snapmaker Orca) as a subprocess.

At most `SLICE_PARALLEL` jobs at once. Each job has its own work folder with
the flat profiles, the log and the result:
- Klipper (U1): `print.gcode` with preview images in the header
- Bambu: `print.gcode.3mf` with `Metadata/plate_N.png`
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
from . import adaptive, bedmesh, bedtemps, calib, catalog, files3d, gcode, nozzle, scene, sinking, swaps
from .library import EXTRA_PROFILES, library  # noqa: F401  (slicer.library() is used all over)
from .profiles import Library, ProfileError

log = logging.getLogger("plateful.slicer")

_sem: asyncio.Semaphore | None = None


def semaphore() -> asyncio.Semaphore:
    global _sem
    if _sem is None:
        _sem = asyncio.Semaphore(config.SLICE_PARALLEL)
    return _sem


def engine_info() -> dict:
    return {
        "available": Path(config.ORCA_BIN).exists() and Path(config.ORCA_PROFILES).is_dir(),
        "version": config.ORCA_VERSION,
    }


class SliceError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass
class SliceJob:
    source: Path  # Originaldatei (STL, 3MF, …)
    source_name: str  # name as the user knows it
    model_id: str  # printer model (catalog.MODELS)
    workdir: Path
    plate: int = 1  # for 3MF: plate (1-based)
    basic: dict = field(default_factory=dict)
    advanced: dict = field(default_factory=dict)  # checked with catalog.clean_advanced
    plate_type: str = "textured"
    filaments: list[str] = field(default_factory=list)  # filament profile per filament of the model
    # own profiles (userprofiles.resolve), already flat: replace the process or filament n
    process_profile: dict | None = None
    filament_data: list[dict | None] = field(default_factory=list)
    use_creator: bool = False  # 3MF: take process and filaments from the file
    creator_foreign: bool = False  # … but they are for another printer: only the shape settings
    thumbnail: bytes | None = None  # PNG from the web app
    edit: list[dict] | None = None  # edit in 3D (scene.clean_edit); the result is then plate 1
    paint: dict | None = None  # painting (scene.clean_paint); STL/OBJ only with edit
    colors: list[str] = field(default_factory=list)  # colour per filament (#RRGGBB), for STL/OBJ
    parts: dict | None = None  # parts and height ranges per source (scene.clean_parts), only with edit
    mixes: str = ""  # mixed colours as mixed_filament_definitions (scene.clean_mixes)
    base_extruder: int | None = None  # whole model in this filament (also a mix), only with edit
    process_name: str | None = None  # Orca process profile picked by the user instead of the quality
    nozzle_type: str | None = None  # brass / stainless_steel / hardened_steel (engine/nozzle.py), None = profile
    calib: dict | None = None  # calibration test (engine/calib.py apply): {"kind", "params"}
    adaptive_mesh: bool = True  # Klipper: BED_MESH_CALIBRATE only over the first layer (engine/bedmesh.py)
    # no spool swaps for this slice: {"mapping", "colors" (the model's own)}; different colours on one slot then get
    # the warning "shared_slot" (engine/swaps.py shared_slots)
    shared_check: dict | None = None
    # materials without a profile of their own on this printer (catalog.filament_choice): the warning
    # "profile_fallback" names the ones the slice uses (_profile_warning) and the profile they were sliced with
    profile_fallbacks: list[dict] = field(default_factory=list)


_HEX = re.compile(r"#[0-9A-Fa-f]{6}")
# Orca: "gcode path conflicts found between WipeTower and BAG 2.stl"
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
    """The printer's process profile whose layer height is closest to layer_height (otherwise "standard")."""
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
    """Write the profiles and the input into the work folder and return the Orca command. The building blocks:
    printer base (_machine_profile), input (_prepare_input), switches (_base_command), process and filaments
    (_process_profile / _design_process, _process_extras, _filament_profiles), advanced values (catalog), the
    calibration test (calib.apply), shrinkage (_apply_shrink)."""
    lib = library()
    m = catalog.model(job.model_id)
    w = job.workdir
    ext = job.source.suffix.lower()
    machine = _machine_profile(lib, m, job)
    machine_p = _write_json(w / "machine.json", machine)
    overrides = catalog.basic_overrides(job.basic, job.plate_type)
    (w / BED_WARNING).unlink(missing_ok=True)
    (w / PROFILE_WARNING).unlink(missing_ok=True)
    inp = _prepare_input(lib, job, machine, overrides, ext)
    if inp.suffix.lower() == ".3mf":
        _flatten_sinking(inp, w)
    cmd = _base_command(job, ext)
    fils: list[dict] = []
    process: dict | None = None
    design = job.use_creator and job.creator_foreign and ext == ".3mf"
    if job.use_creator and ext == ".3mf" and not design:
        cmd += ["--load-settings", machine_p]
    else:
        process = _design_process(lib, m, job, overrides) if design else _process_profile(lib, m, job, overrides)
        _process_extras(job, process)
        fils = _filament_profiles(lib, job)
        _profile_warning(job, job.profile_fallbacks)
        catalog.apply_advanced(job.advanced, job.plate_type, process, fils)
        _bed_warning(job, [i for i, fd in enumerate(fils) if bedtemps.fill_profile(fd, overrides["curr_bed_type"])])
        if ext != ".3mf" and len(fils) > 1:
            # Without a project Orca takes the number of filaments from filament_colour; with only one colour
            # it drops painted areas in filament 2+ (checked with Snapmaker Orca 2.4.1)
            process["filament_colour"] = filament_colours(job.colors, fils)
        if job.calib:
            calib.apply(job.calib, inp, process, fils, machine)
        inp = _apply_shrink(job, inp, fils)
        if m.get("generic"):
            _pin_compatible(machine, [process, *fils])
        process_p = _write_json(w / "process.json", process)
        fil_paths = [_write_json(w / f"filament_{i + 1}.json", fd) for i, fd in enumerate(fils)]
        cmd += ["--load-settings", f"{machine_p};{process_p}", "--load-filaments", ";".join(fil_paths)]
    if inp.suffix.lower() == ".3mf" and adaptive_wanted(job):
        settings = {**machine, **(process if process is not None else files3d.project_values(inp))}
        _apply_adaptive(job, inp, settings)
    cmd.append(str(inp))
    _nozzle_check(lib, job, machine, fils)
    return cmd


BED_WARNING = "bed_warning.json"
PROFILE_WARNING = "profile_warning.json"


def _profile_warning(job: SliceJob, fallbacks: list[dict]) -> None:
    """Filaments sliced with another material's profile (catalog.filament_choice): kept for collect()."""
    if fallbacks:
        _write_json(job.workdir / PROFILE_WARNING, {"filaments": fallbacks})


def _bed_warning(job: SliceJob, unsuitable: list[int]) -> None:
    """Filaments whose profile marks the chosen plate as unsuitable (bed temperature 0, engine/bedtemps.py): kept for
    the slice's warnings. Slicing goes on with the filament's normal bed temperature."""
    if unsuitable:
        _write_json(job.workdir / BED_WARNING, {"filaments": unsuitable, "plate": job.plate_type})


def adaptive_wanted(job: SliceJob) -> dict[int, dict]:
    """Sources with adaptive layer height (parts spec "adaptive", engine/adaptive.py)."""
    return {src: spec for src, spec in (job.parts or {}).items() if spec.get("adaptive")}


def _apply_adaptive(job: SliceJob, inp: Path, settings: dict) -> dict | None:
    """Adaptive layer height into the finished input (after edit, parts and shrinkage, so the heights fit).
    Height ranges with their own layer height keep it. With a prime tower all objects share one profile."""
    srcs = adaptive_wanted(job)
    try:
        if job.source.suffix.lower() == ".3mf":
            objects = scene.source_objects(job.source)
        else:
            with zipfile.ZipFile(inp) as z:
                objects = [oid for oid, _ in adaptive.build_order(z)][:1]
        wanted = {}
        for src, spec in srcs.items():
            if src < len(objects) and objects[src] and objects[src] not in wanted:
                fixed = [
                    (r["min_z"], r["max_z"], float(r["settings"]["layer_height"]))
                    for r in spec["ranges"]
                    if r["settings"].get("layer_height")
                ]
                wanted[objects[src]] = {**spec["adaptive"], "fixed": fixed}
        tower = str(_first(settings.get("enable_prime_tower", "0"))).lower() in ("1", "true")
        info = adaptive.apply(inp, wanted, adaptive.limits(settings), tower and len(job.filaments) > 1, job.workdir)
    except (ValueError, KeyError, OSError, zipfile.BadZipFile):
        log.exception("adaptive layer height failed")
        return None
    return info


def adaptive_preview(job: SliceJob) -> dict:
    """What slicing would write as adaptive layer height (without running Orca): per source its profile."""
    job.workdir.mkdir(parents=True, exist_ok=True)
    build_command(job)
    try:
        info = json.loads((job.workdir / adaptive.INFO_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"objects": {}}
    if job.source.suffix.lower() == ".3mf":
        objects = scene.source_objects(job.source)
    else:
        objects = [o["oid"] for o in info["objects"]][:1]
    src_of = {oid: src for src, oid in reversed(list(enumerate(objects)))}
    out: dict = {"limits": info["limits"], "shared": info["shared"], "objects": {}, "skipped": []}
    for o in info["objects"]:
        src = src_of.get(o["oid"])
        if src is not None and o.get("profile") and src in adaptive_wanted(job):
            out["objects"][str(src)] = {"height": o["height"], "profile": o["profile"]}
    out["skipped"] = [src_of[s["oid"]] for s in info["skipped"] if s["oid"] in src_of]
    return out


def _machine_profile(lib: Library, m: dict, job: SliceJob) -> dict:
    """Printer base: the model's printer profile (a copy), with the nozzle type and text values for the CLI."""
    try:
        machine = (
            json.loads(json.dumps(m["machine_flat"]))
            if m.get("machine_flat")
            else lib.flat("machine", m["machine"], m["vendor"])
        )
    except ProfileError as e:
        raise SliceError("profile_missing", str(e)) from None
    nozzle.apply(machine, job.nozzle_type)
    _text_keys(machine)
    return machine


def _prepare_input(lib: Library, job: SliceJob, machine: dict, overrides: dict, ext: str) -> Path:
    """The file Orca gets: the prepared 3MF project, a 3MF written from an edited STL/OBJ, or the model itself."""
    w = job.workdir
    if ext == ".3mf":
        return _prepare_project(lib, job, machine, overrides)
    if job.edit:
        inp = w / (files3d.safe_stem(job.source_name) + ".3mf")
        try:
            scene.write_mesh_3mf(
                job.source,
                inp,
                job.edit,
                Path(job.source_name).stem,
                (job.paint or {}).get("mesh"),
                job.parts,
                job.base_extruder or 1,
            )
        except scene.EditError as e:
            raise SliceError(str(e)) from None
        return inp
    inp = w / (files3d.safe_stem(job.source_name) + ext)
    if not inp.exists():
        try:
            os.link(job.source, inp)
        except OSError:
            shutil.copyfile(job.source, inp)
    return inp


def _prepare_project(lib: Library, job: SliceJob, machine: dict, overrides: dict) -> Path:
    """A 3MF project: the file's own settings (with the creator's), new painted colours, the edit, the whole model
    in one filament, parts, painting."""
    w = job.workdir
    inp = w / "input.3mf"
    project = None
    if job.use_creator and not job.creator_foreign:
        # project values of a 3MF are flat: process and filament values are in the same dict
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
        # new painted colours beyond the project's: extend the project, otherwise Orca drops them
        try:
            fil_keys = set(lib.flat("filament", (job.filaments or ["Generic PLA"])[0]))
        except ProfileError:
            fil_keys = set()
        skip = ({k for k in machine if not k.startswith("filament_")} - fil_keys) | {
            "printable_area",
            "bed_exclude_area",
        }
        grow = (scene.paint_colors(job.paint), skip, fil_keys, list(job.colors))
    swap = _creator_swaps(lib, job) if job.use_creator and not job.creator_foreign else None
    if swap is not None:  # the file's own filament settings: only the swapped filaments get the chosen profile
        _profile_warning(job, [fb for fb in job.profile_fallbacks if fb["filament"] in swap])
    unsuitable: list[int] = []
    files3d.prepare_project(job.source, inp, project, grow, swap, unsuitable)
    _bed_warning(job, unsuitable)
    prepared = w / "prepared.3mf"
    if job.edit:
        edit = job.edit
        # Project for another bed (e.g. X1 on the U1): Orca itself shifts by half the size difference
        # when loading (same relative to the bed centre). The web app already sends the placements in coordinates
        # of the chosen printer (ModelView), so convert back here, otherwise Orca shifts twice.
        old = scene.project_bed(inp)
        if old and machine.get("printable_area"):
            new = scene.bed_size(machine)
            dx, dy = (new[0] - old[0]) / 2, (new[1] - old[1]) / 2
            if abs(dx) > 0.001 or abs(dy) > 0.001:
                edit = scene.shift_edit(edit, -dx, -dy)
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
        inp.replace(prepared)
        try:
            scene.paint_project(prepared, inp, job.paint)
        except scene.EditError as e:
            raise SliceError(str(e)) from None
        prepared.unlink()
    return inp


def _base_command(job: SliceJob, ext: str) -> list[str]:
    """The Orca call and its switches, before the settings and the input."""
    # Always all plates: `--slice N` (one plate) aborted in Snapmaker Orca 2.4.1 with "file is empty" (not seen with
    # 2.4.2, kept: further plates of a group are sliced in the same run anyway).
    # The wanted plate is then taken from the result. If only another plate fails,
    # run() tries the wanted one alone.
    cmd = [
        *config.ORCA_PREFIX,
        config.ORCA_BIN,
        "--slice",
        "0",
        "--outputdir",
        str(job.workdir),
        "--export-3mf",
        "result.gcode.3mf",
    ]
    if ext == ".3mf":
        cmd.append("--allow-newer-file")
    if job.edit or job.calib:
        # placed already (edited plate, or a calibration plate centred on the bed): Orca must not arrange or
        # turn it (it would turn the shrinkage cross by 45°)
        cmd += ["--arrange", "0", "--orient", "0", "--ensure-on-bed"]
    elif ext != ".3mf":
        cmd += ["--orient", "1", "--arrange", "1"]
    return cmd


def _design_process(lib: Library, m: dict, job: SliceJob, overrides: dict) -> dict:
    """Settings of another printer: the own printer's process with a matching layer height, on top only the file's
    shape settings."""
    project = files3d.project_values(job.source)
    process = _nearest_process(lib, m, project.get("layer_height"))
    process["curr_bed_type"] = overrides["curr_bed_type"]
    for k in catalog.DESIGN_KEYS:
        # -1 means "automatic" on Bambu, Orca rejects it: then the profile's value stays
        if k in project and str(_first(project[k])) != "-1":
            process[k] = project[k]
    return process


def _process_profile(lib: Library, m: dict, job: SliceJob, overrides: dict) -> dict:
    """The process: an own profile, an Orca profile picked by name, else the model's quality level; then the basic
    settings (quality, supports, adhesion, strength, build plate)."""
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
    return process


def _process_extras(job: SliceJob, process: dict) -> None:
    """Mixed colours, and supports only at the painted spots when they are painted but switched off."""
    if job.mixes:
        process["mixed_filament_definitions"] = job.mixes
    if job.basic.get("supports", "off") == "off" and scene.paint_enforces_supports(job.paint):
        process["enable_support"] = "1"
        process["support_type"] = "tree(manual)"
        process["support_on_build_plate_only"] = "0"


def _filament_profiles(lib: Library, job: SliceJob) -> list[dict]:
    """One flat filament profile per filament: the own one (a copy), else the Orca profile by name."""
    fils = []
    for i, name in enumerate(job.filaments or ["Generic PLA"]):
        own = job.filament_data[i] if i < len(job.filament_data) else None
        if own:
            fils.append(json.loads(json.dumps(own)))
            continue
        try:
            fils.append(lib.flat("filament", name))
        except ProfileError as e:
            raise SliceError("profile_missing", str(e)) from None
    return fils


def filament_colours(colors: list[str], fils: list[dict]) -> list[str]:
    """filament_colour for Orca: the colour per filament (#RRGGBB), else the profile's (else white)."""
    return [
        c if _HEX.fullmatch(c or "") else (fd.get("filament_colour") or ["#FFFFFF"])[0]
        for c, fd in zip(colors + [""] * len(fils), fils)
    ]


def _apply_shrink(job: SliceJob, inp: Path, fils: list[dict]) -> Path:
    """Shrinkage compensation (shrink_scale): the input scaled. Calibration tests keep their exact shape (the towers'
    heights are the values), except the shrinkage test: it measures what comes out with the profile's compensation."""
    scale = shrink_scale(fils)
    if scale and (not job.calib or job.calib.get("kind") == "shrink"):
        return _scale_input(job, inp, *scale)
    return inp


SHRINK_KEYS = ("filament_shrink", "filament_shrinkage_compensation_z")


def shrink_scale(fils: list[dict]) -> tuple[float, float] | None:
    """Shrinkage compensation of the filament profiles (Orca's `filament_shrink` XY and
    `filament_shrinkage_compensation_z`, 98 % = 100 mm come out as 98 mm). Orca's CLI (Snapmaker Orca 2.4.2) takes
    the values into its settings but does not scale the model (only the GUI does), so Plateful scales it itself:
    → (factor XY, factor Z), or None for no compensation. Like Orca only when all filaments have the same values.
    The profile values are set to 100 % for Orca, so a later version that applies them does not scale twice."""
    vals = {(calib.shrink_value(f.get(SHRINK_KEYS[0])), calib.shrink_value(f.get(SHRINK_KEYS[1]))) for f in fils}
    for f in fils:
        for k in SHRINK_KEYS:
            if k in f:
                f[k] = ["100%"] if isinstance(f[k], list) else "100%"
    if len(vals) != 1:
        return None
    xy, z = vals.pop()
    if xy == 100 and z == 100:
        return None
    return 100 / xy, 100 / z


def _scale_input(job: SliceJob, inp: Path, sx: float, sz: float) -> Path:
    """The model scaled for shrinkage compensation; an STL/OBJ becomes a 3MF with a scaled build item."""
    w = job.workdir
    if inp.suffix.lower() == ".3mf":
        tmp = w / "unscaled.3mf"
        inp.replace(tmp)
        try:
            scene.scale_project(tmp, inp, sx, sz)
        except (scene.EditError, KeyError, zipfile.BadZipFile) as e:
            raise SliceError("edit_invalid", str(e)) from None
        tmp.unlink()
        return inp
    out = w / (files3d.safe_stem(job.source_name) + ".3mf")
    try:
        scene.write_mesh_3mf(
            inp, out, [{"src": 0, "m": [sx, 0, 0, 0, sx, 0, 0, 0, sz, 0, 0, 0]}], Path(job.source_name).stem
        )
    except scene.EditError as e:
        raise SliceError(str(e)) from None
    if inp.parent == w:
        inp.unlink()  # the link to the source: Orca gets the 3MF
    return out


def _file_type(types: list, i: int) -> str:
    """Material of filament i in a project's filament_type list ("" if missing)."""
    return catalog.loaded_material(types[i]) if i < len(types) and types[i] else ""


def _creator_swaps(lib, job: SliceJob) -> dict[int, tuple[str, dict]]:
    """Settings from the file, but the file's filament is another material than the chosen one (file PETG,
    printer PLA): the chosen profile replaces it, otherwise the print gets the wrong temperatures."""
    try:
        types = files3d.project_values(job.source).get("filament_type") or []
    except (OSError, zipfile.BadZipFile):
        return {}  # prepare_project reports it
    out = {}
    # the slot's material has no profile here, but the file's settings are for it (PET-CF on the U1): keep them
    keep = {fb["filament"] for fb in job.profile_fallbacks if _file_type(types, fb["filament"]) == fb["material"]}
    for i, name in enumerate(job.filaments):
        if i >= len(types):
            break
        if i in keep:
            continue
        own = job.filament_data[i] if i < len(job.filament_data) else None
        try:
            prof = own or lib.flat("filament", name)
        except ProfileError:
            continue
        want = str(_first(prof.get("filament_type")) or "").upper()
        if want and want != str(types[i]).upper():
            out[i] = (name, prof)
    return out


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
    """Another plate from the same Orca run as a result of its own (own folder)."""
    workdir.mkdir(parents=True, exist_ok=True)
    for name in ("result.gcode.3mf", f"plate_{plate}.gcode", "nozzle_warning.json", BED_WARNING, PROFILE_WARNING):
        src, dst = job.workdir / name, workdir / name
        if src.exists() and not dst.exists():
            try:
                os.link(src, dst)
            except OSError:
                shutil.copyfile(src, dst)
    other = replace(job, plate=plate, workdir=workdir, thumbnail=None)
    return collect(other, 0, "", 0)


async def run(job: SliceJob, on_state=None, runner=None) -> dict:
    """Slice. Returns result info (time, grams, file); raises SliceError.
    runner: use another runner instead of Orca here on the server (engine/device.py: on the user's
    device). It gets the job and command and returns (exit code, log, last command, seconds)."""
    if runner is None and not Path(config.ORCA_BIN).exists():
        raise SliceError("engine_missing", config.ORCA_BIN)
    # preparing (edited project written as a new 3MF, profiles) and evaluating (G-code, thumbnails) read and
    # write large files: worker thread, so the event loop stays free
    cmd = await asyncio.to_thread(_prepare, job)
    if runner is not None:
        code, logtext, cmd, secs = await runner(job, cmd)
    else:
        async with semaphore():
            if on_state:
                await on_state("slicing")
            t0 = time.monotonic()
            code, logtext, cmd = await execute(cmd, job.workdir, job.plate)
            secs = round(time.monotonic() - t0, 1)
    return await asyncio.to_thread(_finish, job, cmd, code, logtext, secs)


def _prepare(job: SliceJob) -> list[str]:
    job.workdir.mkdir(parents=True, exist_ok=True)
    cmd = build_command(job)
    (job.workdir / "command.txt").write_text(" ".join(cmd), encoding="utf-8")
    return cmd


def _finish(job: SliceJob, cmd: list[str], code: int | None, logtext: str, secs: float) -> dict:
    (job.workdir / "command.txt").write_text(" ".join(cmd), encoding="utf-8")
    (job.workdir / "slice.log").write_text(logtext, encoding="utf-8")
    return _collect(job, code, logtext, secs)


async def execute(cmd: list[str], workdir: Path, plate: int) -> tuple[int | None, str, list[str]]:
    """Run Orca, adjusted and once more on known errors. Also on the device (engine/device.py)."""
    inp = Path(cmd[-1])
    clamped = single = shared = False
    while True:
        code, logtext = await _orca(cmd, workdir)
        if code == 0 or (workdir / "result.gcode.3mf").exists():
            break
        # adaptive layer height: a prime tower is built after all (engine/adaptive.py), one profile for all
        if not shared and "same variable layer height" in logtext and inp.parent == workdir:
            shared = True
            if await asyncio.to_thread(adaptive.share_written, inp, workdir):
                log.info("adaptive layer height: one shared profile because of the prime tower")
                _retry(workdir, logtext, "adaptive")
                continue
        # project values out of range (Bambu Studio: -1 = "automatic"): adjust, once more
        if not clamped and inp.suffix.lower() == ".3mf" and inp.parent == workdir:
            clamped = True
            fixed = await asyncio.to_thread(files3d.clamp_project, inp, files3d.range_errors(logtext))
            if fixed:
                log.info("Projektwerte angeglichen: %s", ", ".join(fixed))
                _retry(workdir, logtext, "range")
                continue
        # Another plate failed (e.g. prime tower in the way), the wanted one went through, or Orca crashed
        # (a plate it can't handle takes the whole run down): slice only the wanted one
        i = cmd.index("--slice") + 1  # a loader may come before Orca (ORCA_PREFIX, Android)
        if not single and cmd[i] == "0" and ((workdir / f"plate_{plate}.gcode").exists() or crashed(code)):
            single = True
            log.info("Another plate failed, slicing only plate %s", plate)
            _retry(workdir, logtext, "all")
            cmd = [*cmd[:i], str(plate), *cmd[i + 1 :]]
            continue
        break
    return code, logtext, cmd


def _flatten_sinking(inp: Path, w: Path) -> None:
    """Objects sunk below the bed crash Orca's CLI (2.4.1, 2.4.2): flatten the part below the bed (engine/sinking.py)."""
    flat = w / "flat.3mf"
    try:
        changed = sinking.flatten_project(inp, flat)
    except Exception:  # noqa: BLE001 - then Orca gets the file as it is
        log.exception("flattening sunk objects failed")
        flat.unlink(missing_ok=True)
        return
    if changed:
        log.info("flattened sunk objects: %s", ", ".join(changed))
        flat.replace(inp)


def crashed(code: int | None) -> bool:
    """Did Orca die from a signal (segfault, abort), directly (-11) or through a shell/loader (128 + n)?"""
    return code is not None and (code < 0 or code in (134, 136, 139))


def _retry(workdir: Path, logtext: str, tag: str) -> None:
    """Before a second run: keep the first run's log, remove leftovers."""
    (workdir / f"slice.{tag}.log").write_text(logtext, encoding="utf-8")
    (workdir / "result.json").unlink(missing_ok=True)
    for p in workdir.glob("plate_*.gcode"):
        p.unlink()


async def _orca(cmd: list[str], workdir: Path) -> tuple[int | None, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(workdir),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env={**os.environ, "HOME": str(workdir)},
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=config.SLICE_TIMEOUT)
    except TimeoutError:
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
    lines = [
        ln
        for ln in logtext.splitlines()
        if "error" in ln.lower() and "voronoi" not in ln.lower() and "run found error" not in ln.lower()
    ]  # the CLI's closing line says nothing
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
            raise SliceError("slice_failed", "no G-code in the result")
        gname = f"Metadata/plate_{job.plate}.gcode" if f"Metadata/plate_{job.plate}.gcode" in gnames else gnames[0]
        data = z.read(gname)
        plate_no = int(gname.split("_")[-1].split(".")[0])
        plate_png = (
            z.read(f"Metadata/plate_{plate_no}.png") if f"Metadata/plate_{plate_no}.png" in z.namelist() else None
        )
    st = gcode.stats_from_bytes(data)
    n_fil = len(job.filaments) if job.filaments else len(st.get("grams") or [1])
    used = gcode.used_filaments(data, max(n_fil, 1))
    thumb = job.thumbnail or plate_png
    if not thumb and job.source.suffix.lower() == ".3mf":
        thumb = files3d.plate_thumbnail(job.source, job.plate)
    if m["output"] == "gcode":
        pngs = [thumb] if thumb else [gcode.solid_png(300, 300)]
        if job.adaptive_mesh:
            data = bedmesh.adapt(data, _bed_box(job.model_id))
        out = job.workdir / "print.gcode"
        data = gcode.insert_thumbnails(data, pngs)
        out.write_bytes(data)
    else:
        out = job.workdir / "print.gcode.3mf"
        replace, drop = _one_plate(res3mf, plate_no)
        if thumb:
            replace[f"Metadata/plate_{plate_no}.png"] = thumb
        gcode.rewrite_3mf(res3mf, out, replace, drop)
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
        **(swaps.scan(data) if len(used) > 1 else {}),  # layers per filament: swaps with more colours than slots
        **_warnings(job, res3mf, plate_no, logtext, used),
    }


def _bed_box(model_id: str) -> bedmesh.Box | None:
    """The bed from the model's profile, for G-code without printable_area."""
    size = catalog.capabilities(model_id).get("bed_size")
    return (0.0, 0.0, float(size[0]), float(size[1])) if size else None


_MODEL_ID = re.compile(r'(<metadata key="printer_model_id" value=")([^"]*)(")')


def _printer_model_id(res3mf: Path) -> dict:
    """Orca's CLI leaves `printer_model_id` in slice_info.config empty. Bambu printers then warn that the file
    wasn't sliced for them and wait until someone confirms on the printer. Fill it in from the printer model."""
    try:
        with zipfile.ZipFile(res3mf) as z:
            info = z.read("Metadata/slice_info.config").decode()
            cfg = json.loads(z.read(files3d.PROJECT_CFG))
    except (KeyError, ValueError, OSError, zipfile.BadZipFile):
        return {}
    mid = catalog.BAMBU_MODEL_IDS.get(cfg.get("printer_model") or "")
    new = _MODEL_ID.sub(lambda x: x[1] + mid + x[3], info) if mid else info  # one entry per plate
    return {"Metadata/slice_info.config": new.encode()} if new != info else {}


_PLATE_FILE = re.compile(r"Metadata/(?:plate|plate_no_light|top|pick)_(\d+)(?:\.|_)")
_PLATE_INFO = re.compile(r'\s*<plate>.*?<metadata key="index" value="(\d+)"/>.*?</plate>', re.S)


_REL = re.compile(r'[ \t]*<Relationship\b[^>]*\bTarget="/([^"]+)"[^>]*/>\n?')


def _rel(m: re.Match, drop: set, names: set, plate: int) -> str:
    if m[1] not in drop:
        return m[0]
    if not m[1].endswith(".png"):
        return ""
    own = _PLATE_FILE.sub(lambda x: x[0].replace(f"_{x[1]}", f"_{plate}", 1), m[1], count=1)
    return m[0].replace(m[1], own) if own in names and own not in drop else ""


def _one_plate(res3mf: Path, plate: int) -> tuple[dict, set]:
    """Print file for Bambu printers: only the wanted plate, like Bambu Studio's export of one plate. Orca slices
    all plates (see run()); with several G-codes in the file the printer could start another plate. Also names
    the printer model (_printer_model_id). → (entries to replace, entries to leave out)"""
    replace = _printer_model_id(res3mf)
    with zipfile.ZipFile(res3mf) as z:
        names = set(z.namelist())
        try:
            cfg = json.loads(z.read(files3d.PROJECT_CFG))
        except (KeyError, ValueError):
            cfg = {}
        drop = {n for n in names if (m := _PLATE_FILE.match(n)) and int(m[1]) != plate}
        for n in names:  # references to the entries left out: to this plate's (cover picture) or gone
            if n.endswith(".rels"):
                text = z.read(n).decode()
                new = _REL.sub(lambda m: _rel(m, drop, names, plate), text)
                if new != text:
                    replace[n] = new.encode()
        try:
            info = replace.get("Metadata/slice_info.config") or z.read("Metadata/slice_info.config")
        except KeyError:
            info = None
    if info is not None:
        text = info.decode()
        new = _PLATE_INFO.sub(lambda m: m[0] if int(m[1]) == plate else "", text)
        new = _bbl_header(_nozzle_info(new, cfg))
        if new != text:
            replace["Metadata/slice_info.config"] = new.encode()
    return replace, drop


# Bambu Studio version the file is written for, as upstream Orca writes it (SLIC3R_VERSION in its version.inc)
BBL_CLIENT_VERSION = "02.08.01.55"


def _bbl_header(text: str) -> str:
    """Snapmaker Orca writes its own header (X-SM-Client-…, empty version) where Bambu Studio and upstream Orca
    write X-BBL-Client-Type and -Version."""
    text = text.replace('key="X-SM-Client-Type"', 'key="X-BBL-Client-Type"')
    return re.sub(
        r'key="X-SM-Client-Version" value="[^"]*"', f'key="X-BBL-Client-Version" value="{BBL_CLIENT_VERSION}"', text
    )


_VOLUME = {
    "standard": ("0", "Standard"),
    "high_flow": ("1", "High Flow"),
    "hybrid": ("2", "Hybrid"),
    "tpu_high_flow": ("3", "TPU High Flow"),
}


def _nozzle_info(text: str, cfg: dict) -> str:
    """The nozzle in slice_info.config the way Bambu Studio writes it (extruder and flow type, a <nozzle> entry,
    nozzle per filament). Orca leaves it out, and an X1 then pauses at the start: "The current nozzle setting
    does not match the slicing file" (0500803C)."""
    if "<nozzle " in text:
        return text
    dia = cfg.get("nozzle_diameter") or ["0.4"]
    dia = dia[0] if isinstance(dia, list) else dia
    try:
        dia = f"{float(dia):g}"
    except (TypeError, ValueError):
        return text
    vol = cfg.get("nozzle_volume_type") or ["standard"]
    vol = str(vol[0] if isinstance(vol, list) else vol).lower().replace(" ", "_")
    vnum, vname = _VOLUME.get(vol, _VOLUME["standard"])
    text = re.sub(
        r'(\s*)(<metadata key="printer_model_id")',
        rf'\1<metadata key="extruder_type" value="0"/>\1<metadata key="nozzle_volume_type" value="{vnum}"/>\1\2',
        text,
    )
    text = re.sub(
        r'(<filament id="[^"]*"(?:(?!nozzle_diameter=)[^>])*?)\s*/>',
        rf'\1 group_id="0" nozzle_diameter="{float(dia):.2f}" volume_type="{vname}"/>',
        text,
    )
    return re.sub(
        r"(\n?)(\s*)(<warning\b|</plate>)",
        rf'\1\2<nozzle id="0" extruder_id="1" nozzle_diameter="{dia}" volume_type="{vname}"/>\1\2\3',
        text,
        count=1,
    )


# Orca's own warnings in slice_info.config (`<warning msg=… level=… error_code=…/>` per plate) and the CLI's
# "got warnings: …" log line (only when Orca logs at info level). The pre-print check (lib/precheck.js) explains them.
_ORCA_WARNING = re.compile(r"<warning\b([^>]*)/?>")
_ATTR = re.compile(r'(\w+)\s*=\s*"([^"]*)"')
_PLATE_INFO_ANY = re.compile(r'<plate>.*?<metadata key="index" value="(\d+)"/>.*?</plate>', re.S)
_LOG_WARNING = re.compile(r"got warnings:\s*(.+)")


def orca_warnings(info: str, plate: int, logtext: str = "") -> list[dict]:
    out = []
    for m in _PLATE_INFO_ANY.finditer(info):
        if int(m[1]) != plate:
            continue
        for w in _ORCA_WARNING.finditer(m[0]):
            a = dict(_ATTR.findall(w[1]))
            msg = a.get("msg", "").strip()
            if msg:
                out.append(
                    {
                        "code": "orca",
                        "msg": msg[:300],
                        "error_code": a.get("error_code") or None,
                        "level": int(a["level"]) if a.get("level", "").isdigit() else None,
                    }
                )
    for m in _LOG_WARNING.finditer(logtext or ""):
        msg = m[1].strip()[:300]
        if msg and all(w["msg"] != msg for w in out):
            out.append({"code": "orca", "msg": msg, "error_code": None, "level": None})
    return out


def _warnings(
    job: SliceJob,
    res3mf: Path | None = None,
    plate: int | None = None,
    logtext: str = "",
    used: list[int] | None = None,
) -> dict:
    out = []
    if job.shared_check:  # several colours on one slot and no spool swap: all print in the spool's colour
        shared = swaps.shared_slots(job.shared_check.get("mapping") or [], job.shared_check.get("colors") or [], used)
        if shared:
            out.append({"code": "shared_slot", "slots": shared})
    p = job.workdir / PROFILE_WARNING
    if p.exists():
        try:
            fbs = json.loads(p.read_text(encoding="utf-8")).get("filaments") or []
        except (OSError, ValueError):
            fbs = []
        fbs = [fb for fb in fbs if used is None or fb.get("filament") in used]  # only this plate's filaments
        if fbs:
            out.append({"code": "profile_fallback", "filaments": fbs})
    p = job.workdir / "nozzle_warning.json"
    if p.exists():
        try:
            out.append({"code": "nozzle_too_soft", **json.loads(p.read_text(encoding="utf-8"))})
        except (OSError, ValueError):
            pass
    p = job.workdir / BED_WARNING
    if p.exists():
        try:
            out.append({"code": "bed_unsuitable", **json.loads(p.read_text(encoding="utf-8"))})
        except (OSError, ValueError):
            pass
    if res3mf is not None:
        try:
            with zipfile.ZipFile(res3mf) as z:
                info = z.read("Metadata/slice_info.config").decode(errors="ignore")
        except (KeyError, OSError, zipfile.BadZipFile):
            info = ""
        out += orca_warnings(info, plate or job.plate, logtext)
    return {"warnings": out} if out else {}
