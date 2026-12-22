// Calibration K3: overhangs and bridges → personal limits for the smart settings.
export default {
  smart: {
    limits: 'Using your limits from the overhang test ({a} overhang, {b} bridge).',
  },
  calib: {
    overhang_fins: 'Overhangs (angle from vertical)',
    overhang_bridges: 'Bridges (length)',
    pick_overhang_both: 'What still printed cleanly? Tap the last clean overhang and the longest clean bridge.',
    pick_overhang_hint:
      'Clean means: a smooth underside, no sagging or frayed lines, the edge still in shape. Slightly rough spots are fine. When in doubt, take the step before.',
    pick_overhang_start: 'First tap an overhang and a bridge.',
    pick_overhang: 'Now tap the last clean overhang.',
    pick_bridge: 'Now tap the longest clean bridge.',
    overhang_result: 'Your limits: {a} overhang, {b} bridge',
    overhang_capped:
      '{a} looked clean, at most {max} is kept: beyond that a wrong pick would print without needed supports.',
    overhang_warn: 'The smart settings will add fewer supports with this. Better pick a little carefully.',
    overhang_saved: 'Saved: {a} overhang and {b} bridge for {material} on {printer}.',
    overhang_use:
      'From now on the smart settings use these limits instead of the fixed ones (55° and 20 mm) when you print. That means fewer unnecessary supports. The printer profiles stay as they are.',
    overhang_now_sub: 'From the overhang and bridge test',
    overhang_known: 'Measured: {v}',
    kind: {
      overhang: 'Overhangs and bridges',
    },
    explain: {
      overhang:
        'Fins with overhangs from 30 to 70° and bridges from 10 to 50 mm, printed without supports. What comes out clean are your printer’s limits with this material.',
    },
    value: {
      overhang_angle: 'Overhang',
      bridge_length: 'Bridge',
      overhang_limits: 'Overhang · bridge',
    },
  },
};
