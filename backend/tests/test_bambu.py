from app.printers.bambu import _chamber


def test_chamber_new_firmware():
    assert _chamber({"device": {"ctc": {"info": {"temp": 28}, "state": 0}}}) == {"cur": 28, "target": None}


def test_chamber_packed_target():
    assert _chamber({"device": {"ctc": {"info": {"temp": (45 << 16) | 38}}}}) == {"cur": 38, "target": 45}


def test_chamber_old_firmware():
    assert _chamber({"chamber_temper": 31.4}) == {"cur": 31, "target": None}


def test_chamber_missing():
    assert _chamber({"chamber_temper": 0}) is None
    assert _chamber({}) is None


def _adapter():
    from app.printers.bambu import BambuAdapter

    return BambuAdapter({"id": 1, "model": "bambu_x1c", "host": "127.0.0.1"}, lambda *a: None)


def test_cancelled_print_is_idle():
    st = _adapter()._normalize({"gcode_state": "FAILED", "print_error": 0x0300400C})
    assert st["status"] == "idle"
    assert not st.get("error")


def test_failed_print_stays_error():
    st = _adapter()._normalize({"gcode_state": "FAILED", "print_error": 0x07008011})
    assert st["status"] == "error"
    assert st["error"] == "bambu_07008011"


def test_failed_without_code_is_idle():
    assert _adapter()._normalize({"gcode_state": "FAILED", "print_error": 0})["status"] == "idle"


def test_can_start_after_failed_print():
    a = _adapter()
    a.state = {**a.state, "status": "error", "error": "bambu_07008011"}
    a.check_ready([0])
