from app.engine import catalog


def test_clean_advanced_keeps_only_valid():
    v = catalog.clean_advanced(
        {
            "layer_height": "0.16",
            "wall_loops": 3.4,
            "sparse_infill_density": "25%",
            "sparse_infill_pattern": "gyroid",
            "seam_position": "irgendwo",
            "only_one_wall_top": "false",
            "nozzle_temperature": 900,
            "unbekannt": 1,
            "brim_width": "",
            "outer_wall_speed": "abc",
        }
    )
    assert v == {
        "layer_height": 0.16,
        "wall_loops": 3,
        "sparse_infill_density": 25,
        "sparse_infill_pattern": "gyroid",
        "only_one_wall_top": False,
    }


def test_apply_advanced_process_and_filament():
    process = {"layer_height": "0.2", "outer_wall_speed": ["200", "500"], "sparse_infill_density": "15%"}
    fils = [
        {
            "nozzle_temperature": ["220"],
            "textured_plate_temp": ["60"],
            "textured_plate_temp_initial_layer": ["60"],
            "hot_plate_temp": ["60"],
        },
        {"nozzle_temperature": ["230"]},
    ]
    adv = catalog.clean_advanced(
        {
            "layer_height": 0.12,
            "outer_wall_speed": 150,
            "sparse_infill_density": 40,
            "nozzle_temperature": 215,
            "bed_temperature": 65,
            "enable_prime_tower": False,
        }
    )
    catalog.apply_advanced(adv, "textured", process, fils)
    assert process["layer_height"] == "0.12"
    assert process["outer_wall_speed"] == ["150", "150"]  # a list stays a list
    assert process["sparse_infill_density"] == "40%"
    assert process["enable_prime_tower"] == "0"
    assert fils[0]["nozzle_temperature"] == ["215"] and fils[1]["nozzle_temperature"] == ["215"]
    # bed: only the keys of the chosen plate
    assert fils[0]["textured_plate_temp"] == ["65"] and fils[0]["textured_plate_temp_initial_layer"] == ["65"]
    assert fils[0]["hot_plate_temp"] == ["60"]


def test_advanced_defaults():
    process = {
        "layer_height": "0.2",
        "outer_wall_speed": ["200", "500"],
        "sparse_infill_density": "15%",
        "only_one_wall_top": "1",
    }
    fil = {"nozzle_temperature": ["220"], "hot_plate_temp": ["55"]}
    d = catalog.advanced_defaults(process, fil, "smooth")
    assert d["layer_height"] == 0.2 and d["outer_wall_speed"] == 200 and d["sparse_infill_density"] == 15
    assert d["only_one_wall_top"] is True and d["nozzle_temperature"] == 220 and d["bed_temperature"] == 55
    assert d["fuzzy_skin"] == "none"  # missing in the profile → Orca default
    assert "wall_loops" not in d
