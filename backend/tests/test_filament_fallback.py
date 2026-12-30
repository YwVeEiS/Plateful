"""Filament profile for a material the printer has no profile of its own for (engine/catalog.py family,
pick_filament_info): a U1 tool with PET-CF was sliced with "Generic PLA". Now it takes the closest related profile
(PETG-CF), and only falls back to PLA with the slice warning "profile_fallback"."""

import pytest

from app.engine import catalog, slicer
from app.printing.slices import used_fallbacks

from .test_machines import APP_PROFILES, lib  # noqa: F401

needs_profiles = pytest.mark.skipif(not APP_PROFILES.is_dir(), reason="Orca profiles missing")


@pytest.mark.parametrize(
    "material,want",
    [
        ("PET-CF", ["PET-GF", "PETG-CF", "PETG-GF", "PETG"]),
        ("PETG-GF", ["PETG-CF", "PETG"]),
        ("PA12-CF", ["PA12-GF", "PA-CF", "PA-GF", "PA12", "PA"]),
        ("ASA-CF", ["ASA-GF", "ABS-CF", "ABS-GF", "ASA", "ABS"]),
        ("PLA-CF", ["PLA-GF", "PLA"]),
        ("ASA-AERO", ["ASA", "ABS"]),
        ("PCTG", ["PETG"]),
        ("HIPS", ["ABS"]),
        ("TPU-AMS", ["TPU"]),
        ("PLA+", ["PLA"]),
        ("PETG HF", ["PETG"]),
        ("PP", []),
        ("PPS", []),
    ],
)
def test_family_of_a_material(material, want):
    assert catalog.family(material) == want


def test_a_fibre_subtype_joins_the_material():
    assert catalog.loaded_material("PET", "CF") == "PET-CF"
    assert catalog.loaded_material("pa", "gf") == "PA-GF"
    assert catalog.loaded_material("PET", None) == "PETG"
    assert catalog.loaded_material("PLA", "Silk") == "PLA"
    assert catalog.loaded_material("PETG-CF", "CF") == "PETG-CF"


@pytest.mark.parametrize("material", ["PET-CF", "PA-CF", "PC", "ASA", "ABS", "PETG", "TPU", "PA12-CF", "HIPS"])
def test_family_never_falls_back_to_pla(material):
    assert not any(t.startswith("PLA") for t in catalog.family(material))


# every material the slot sheet offers (frontend SlotFilament.svelte MATERIALS) → (profile's type, fallback kind)
U1 = {
    "PLA": ("PLA", None),
    "PETG": ("PETG", None),
    "ABS": ("ABS", None),
    "ASA": ("ASA", None),
    "TPU": ("TPU", None),
    "PC": ("PC", None),
    "PA": ("PA", None),
    "PLA-CF": ("PLA-CF", None),
    "PETG-CF": ("PETG-CF", None),
    "PET-CF": ("PETG-CF", "family"),
    "PA-CF": ("PA-CF", None),
    "PVA": ("PVA", None),
    "HIPS": ("ABS", "family"),
    "PP": ("PLA", "none"),
}
BAMBU = {**{m: (m, None) for m in U1}, "PET-CF": ("PET-CF", None), "HIPS": ("HIPS", None), "PP": ("PP", None)}


def _cases():
    for mat, want in U1.items():
        yield "snapmaker_u1", mat, *want
    for model in ("bambu_x1c", "bambu_p1s"):
        for mat, want in BAMBU.items():
            yield model, mat, *want


@needs_profiles
@pytest.mark.parametrize("model,material,want_type,kind", list(_cases()))
def test_profile_for_every_offered_material(lib, model, material, want_type, kind):  # noqa: F811
    name, got = catalog.pick_filament_info(lib, model, material)
    assert got == kind, name
    assert catalog._norm_type(lib.flat("filament", name)["filament_type"][0]) == want_type, name  # noqa: SLF001
    assert catalog.pick_filament(lib, model, material) == name


@needs_profiles
def test_u1_pet_cf_takes_the_petg_cf_profile(lib):  # noqa: F811
    assert catalog.pick_filament(lib, "snapmaker_u1", "PET-CF") == "Generic PETG-CF @U1 0.4 nozzle"


@needs_profiles
def test_filament_choice_names_the_fallbacks(lib):  # noqa: F811
    tools = [
        {"index": 0, "type": "PLA"},
        {"index": 1, "type": "PET-CF"},
        {"index": 2, "type": "PP"},
        {"index": 3, "type": "PETG", "profile": {"name": "Generic PETG @U1 0.4 nozzle"}},
    ]
    names, fallbacks = catalog.filament_choice("snapmaker_u1", tools, [0, 1, 2, 3], [{}, {}, {}, {}])
    assert names == [
        "Generic PLA @U1 0.4 nozzle",
        "Generic PETG-CF @U1 0.4 nozzle",
        "Generic PLA @U1 0.4 nozzle",
        "Generic PETG @U1 0.4 nozzle",
    ]
    assert fallbacks == [
        {"filament": 1, "material": "PET-CF", "profile": "Generic PETG-CF @U1 0.4 nozzle", "kind": "family"},
        {"filament": 2, "material": "PP", "profile": "Generic PLA @U1 0.4 nozzle", "kind": "none"},
    ]
    assert catalog.filament_profiles("snapmaker_u1", tools, [0, 1, 2, 3], [{}, {}, {}, {}]) == names


@needs_profiles
def test_u1_pet_with_a_fibre_subtype(lib):  # noqa: F811
    name, kind = catalog.pick_filament_info(lib, "snapmaker_u1", "PET", "CF")
    assert (name, kind) == ("Generic PETG-CF @U1 0.4 nozzle", "family")
    _, fbs = catalog.filament_choice("snapmaker_u1", [{"index": 0, "type": "PET", "sub_type": "CF"}], [0], [{}])
    assert fbs[0]["material"] == "PET-CF"


@needs_profiles
def test_bambu_filament_id_still_wins(lib):  # noqa: F811
    m = catalog.model("bambu_x1c")
    c = next(c for c in catalog._filaments_for(lib, m["machine"]) if c["id"] and c["type"] == "PETG")  # noqa: SLF001
    assert catalog.pick_filament_info(lib, "bambu_x1c", "PLA", bambu_id=c["id"]) == (c["name"], None)
    assert catalog.pick_filament(lib, "bambu_x1c", "PLA", bambu_id=c["id"]) == c["name"]
    tools = [{"index": 0, "type": "PETG", "bambu_id": c["id"]}]
    assert catalog.filament_choice("bambu_x1c", tools, [0], [{}]) == ([c["name"]], [])


FB = [
    {"filament": 0, "material": "PET-CF", "profile": "P", "kind": "family"},
    {"filament": 1, "material": "PP", "profile": "Q", "kind": "none"},
]


def test_fallbacks_the_user_overrode_are_dropped():
    assert used_fallbacks(FB, [], []) == FB
    assert used_fallbacks(FB, ["Generic PETG @U1 0.4 nozzle"], []) == FB[1:]  # Orca profile picked by name
    assert used_fallbacks(FB, [None, None], [None, {"filament_type": ["PP"]}]) == FB[:1]  # own profile


def _job(tmp_path, **kw):
    return slicer.SliceJob(
        source=tmp_path / "a.3mf", source_name="a.3mf", model_id="snapmaker_u1", workdir=tmp_path, **kw
    )


def test_slice_warning_names_the_fallbacks_of_the_plate(tmp_path):
    job = _job(tmp_path, profile_fallbacks=FB)
    assert "warnings" not in slicer._warnings(job)  # noqa: SLF001  (nothing written by the build yet)
    slicer._profile_warning(job, FB)  # noqa: SLF001
    assert {"code": "profile_fallback", "filaments": FB} in slicer._warnings(job)["warnings"]  # noqa: SLF001
    assert (
        slicer._warnings(job, used=[1])["warnings"]
        == [  # noqa: SLF001
            {"code": "profile_fallback", "filaments": FB[1:]}
        ]
    )
    assert "warnings" not in slicer._warnings(job, used=[2])  # noqa: SLF001


@needs_profiles
def test_file_settings_for_the_slots_material_are_kept(lib, tmp_path, monkeypatch):  # noqa: F811
    # 3MF made for PET-CF and PP on a U1 that has no profile for either: the file's PET-CF settings stay, the
    # PLA-file filament on the PP slot gets the fallback profile
    monkeypatch.setattr(slicer.files3d, "project_values", lambda src: {"filament_type": ["PET-CF", "PLA"]})
    fbs = [
        {"filament": 0, "material": "PET-CF", "profile": "Generic PETG-CF @U1 0.4 nozzle", "kind": "family"},
        {"filament": 1, "material": "PP", "profile": "Generic PLA @U1 0.4 nozzle", "kind": "none"},
    ]
    job = _job(
        tmp_path,
        filaments=["Generic PETG-CF @U1 0.4 nozzle", "Generic PLA @U1 0.4 nozzle"],
        profile_fallbacks=fbs,
        use_creator=True,
    )
    assert slicer._creator_swaps(lib, job) == {}  # noqa: SLF001  (PLA profile = file's PLA: nothing to swap)
    monkeypatch.setattr(slicer.files3d, "project_values", lambda src: {"filament_type": ["PET-CF", "PETG"]})
    assert list(slicer._creator_swaps(lib, job)) == [1]  # noqa: SLF001
