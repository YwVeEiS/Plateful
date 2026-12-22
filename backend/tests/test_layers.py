import struct

from app.engine import layers

GCODE = """\
G90
M83
G1 X0 Y0 E5 ; start line before the first layer, doesn't belong to it
;LAYER_CHANGE
;Z:0.2
;TYPE:Outer wall
G1 X10 Y10 F3000
G1 X20 Y10 E1
G1 X30 Y10 E1
G1 X30 Y20 E1
G0 X50 Y50
;TYPE:Sparse infill
G1 X60 Y50 E-0.8
G1 X60 Y60 E1
T2
G2 X70 Y60 I5 J0 E1
; CHANGE_LAYER
; Z_HEIGHT: 0.4
; FEATURE: Internal Bridge
M620 S3A
G1 X80 Y60 E1
;TYPE:Custom
G1 X0 Y0 E3
;LAYER_CHANGE
;Z:0.6
; filament_colour = #FFFFFF;#e5484d
"""


def read(b):
    assert b[:4] == b"PLL2"
    L, N = struct.unpack_from("<II", b, 4)
    lay = [struct.unpack_from("<fI", b, 12 + 8 * i) for i in range(L)]
    co = struct.unpack_from(f"<{4 * N}h", b, 12 + 8 * L)
    off = 12 + 8 * L + 8 * N
    segs = [tuple(c / 100 for c in co[4 * i : 4 * i + 4]) for i in range(N)]
    c = off + 2 * N
    colours = [b[c + 1 + 3 * i : c + 4 + 3 * i].hex() for i in range(b[c])]
    return lay, segs, list(b[off : off + N]), list(b[off + N : off + 2 * N]), colours


def test_parse(tmp_path):
    p = tmp_path / "t.gcode"
    p.write_text(GCODE)
    lay, segs, kinds, tools, colours = read(layers.parse(p))
    assert colours == ["ffffff", "e5484d"]
    # Two layers; the empty one at the end (only end G-code) is dropped
    assert [round(z, 2) for z, _ in lay] == [0.2, 0.4]
    # straight continuation X10→X20→X30 becomes one segment, then upwards
    assert segs[0] == (10, 10, 30, 10) and segs[1] == (30, 10, 30, 20)
    # retraction (negative E) and G0 produce nothing; infill starts at 60/50
    assert segs[2] == (60, 50, 60, 60)
    assert kinds[:3] == [0, 0, 3]
    # arc G2 with T2: several pieces, ends exactly at 70/60
    arc = [s for s, t in zip(segs, tools) if t == 2]
    assert len(arc) >= 2 and arc[-1][2:] == (70, 60)
    # second layer: Bambu marker, bridge, tool from M620; Custom doesn't belong to it
    second = lay[1][1]
    assert segs[second:] == [(70, 60, 80, 60)]
    assert kinds[second] == layers.TYPES.index("Bridge") and tools[second] == 3
