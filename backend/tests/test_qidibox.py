from app.printers import qidibox

FILAS = """[fila1]
filament = PLA
type = PLA
[fila40]
type = PETG
[colordict]
1 = #FAFAFA
2 = #060606
[vendor_list]
0 = Generic
1 = QIDI
"""


def variables():
    v = {"box_count": 2, "enable_box": 1}
    for i in range(8):
        v.update({f"slot{i}": 1, f"filament_slot{i}": 1, f"color_slot{i}": 1, f"vendor_slot{i}": 1})
    v.update({"slot0": 2, "slot5": 0, "filament_slot6": "40", "color_slot6": 2})
    return v


def test_two_boxes_give_eight_lanes():
    t = qidibox.tools(variables(), qidibox.parse_filas(FILAS))
    assert [x["label"] for x in t] == ["1A", "1B", "1C", "1D", "2A", "2B", "2C", "2D"]
    assert t[0] == {**t[0], "type": "PLA", "color": "#FAFAFA", "vendor": "QIDI", "loaded": True}
    assert t[5]["empty"] and t[5]["type"] is None
    assert (t[6]["type"], t[6]["color"], t[6]["loaded"]) == ("PETG", "#060606", None)


def test_switched_off_or_missing():
    assert qidibox.box_count({}) == 0
    assert qidibox.box_count({"box_count": 2, "enable_box": 0}) == 0
    assert qidibox.parse_filas("not a config") == {}


def test_map_commands():
    assert qidibox.map_commands([5, -1, 0]) == [
        "SAVE_VARIABLE VARIABLE=value_t0 VALUE=\"'slot5'\"",
        "SAVE_VARIABLE VARIABLE=value_t2 VALUE=\"'slot0'\"",
    ]
