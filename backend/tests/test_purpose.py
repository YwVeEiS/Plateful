"""Purpose chips (B8): only "decor" adds something to the basic settings (seam at the back, ironing on top)."""
from app.engine import catalog


def test_clean_basic_keeps_only_known_finish():
    assert catalog.clean_basic({"finish": "decor"})["finish"] == "decor"
    assert "finish" not in catalog.clean_basic({"finish": "glitzer"})
    assert "finish" not in catalog.clean_basic({})
    assert catalog.clean_basic(None) == catalog.BASIC_DEFAULTS


def test_decor_sets_seam_and_ironing():
    o = catalog.basic_overrides(catalog.clean_basic({"quality": "fine", "strength": "light", "finish": "decor"}),
                                "textured")
    assert o["seam_position"] == "back"
    assert o["ironing_type"] == "topmost"
    assert o["wall_loops"] == "2" and o["sparse_infill_density"] == "10%"
    # the values are valid choices of "Advanced", so the user can still change them there
    assert "back" in catalog.ADVANCED_BY_KEY["seam_position"]["options"]
    assert "topmost" in catalog.ADVANCED_BY_KEY["ironing_type"]["options"]


def test_without_finish_nothing_extra():
    o = catalog.basic_overrides(catalog.clean_basic({"strength": "strong"}), "textured")
    assert "seam_position" not in o and "ironing_type" not in o


def test_advanced_wins_over_decor():
    process = catalog.basic_overrides(catalog.clean_basic({"finish": "decor"}), "textured")
    catalog.apply_advanced(catalog.clean_advanced({"seam_position": "random"}), "textured", process, [])
    assert process["seam_position"] == "random"
