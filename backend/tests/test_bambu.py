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
