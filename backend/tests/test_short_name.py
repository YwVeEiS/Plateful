from app.push import _pretty, short_name


def test_short_name_keeps_start_and_end():
    n = "Super Long Model Name with many parts v2 final FINAL 0.2mm PLA U1 4colors"
    s = short_name(n)
    assert len(s) <= 48
    assert s.startswith("Super Long Model Name")
    assert s.endswith("PLA U1 4colors")
    assert "…" in s
    assert short_name("Clip Halter") == "Clip Halter"


def test_pretty_cuts_long_job_names():
    assert _pretty("Clip_Halter_3.gcode") == "Clip Halter"
    long = _pretty("plate/Super_Long_Model_Name_with_many_parts_v2_final_FINAL_0.2mm_PLA_U1_4colors.gcode.3mf")
    assert len(long) <= 48 and long.endswith("U1 4colors")
