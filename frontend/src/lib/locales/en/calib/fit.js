// Calibration K2: fit (tolerance) and dimensional accuracy (shrinkage).
export default {
  adv: {
    f: {
      xy_hole_compensation: 'Hole compensation',
    },
  },
  profiles: {
    f: {
      filament_shrink: 'Shrinkage compensation XY',
      filament_shrinkage_compensation_z: 'Shrinkage compensation Z',
    },
  },
  errors: {
    measure_missing: 'Please enter X and Y.',
    measure_range: 'The result is outside 90 to 110 %. Please check the sizes.',
    measure_range_x: 'X is more than 3 % off the nominal size. A typo? Otherwise please measure again.',
    measure_range_y: 'Y is more than 3 % off the nominal size. A typo? Otherwise please measure again.',
    measure_range_z: 'Z is more than 3 % off the nominal size. A typo? Otherwise please measure again.',
    fit_missing: 'There is no fit test for this material on this printer yet.',
  },
  calib: {
    pin: 'pin',
    hole: 'Hole {n}',
    pick_fit: 'Which hole does the pin still go into? Tap the tightest one.',
    pick_fit_hint:
      'Push the hexagon pin out of the last hole and try the holes, from the loosest to the tightest. It should go in without force and turn. The number below a hole is the clearance per side.',
    decimal: '.',
    pick_shrink: 'Measure the cross with a caliper and enter the sizes.',
    pick_shrink_hint:
      'Let it cool down completely first. X is the arm with the notch at its end. Measure at about half the height, not at the bottom edge.',
    shrink_tools: 'You need a caliper to evaluate it.',
    shrink_pla: 'Usually not needed for PLA and PETG: they hardly shrink. Worth it mostly for ASA, ABS, PA and PC.',
    measure_drawing: 'Measuring cross from the top with the sizes X and Y',
    measure_hint: 'Measured over the full length of the arms, end to end. Z is the height.',
    measure_x: 'X (arm with notch)',
    measure_y: 'Y',
    measure_z: 'Z (height)',
    measure_nominal: 'nominal {v} mm',
    measure_number: 'Please enter numbers only, e.g. 99.6.',
    measure_calc: 'Calculate',
    fit_result: 'Clearance for fits: {v} per side',
    fit_save: 'Save',
    fit_saved: 'Saved: {v} clearance per side for {material} on {printer}.',
    fit_use:
      'When designing: leave this much room per side so parts fit into each other. When printing a model you can use the value as hole compensation with “Use for this model”.',
    fit_now_sub: 'Clearance per side, from the fit test',
    fit_known: 'Measured: {v} clearance per side',
    fit_hint_title: 'Hole compensation from the fit test active',
    fit_offer: 'Fit test: {v} mm clearance for {material}',
    fit_offer_text:
      'For parts that should fit into each other and are designed without clearance: holes get bigger by this value.',
    fit_take: 'Use for this model',
    fit_taken: 'Hole compensation taken for this model.',
    kind: {
      fit: 'Fit',
      shrink: 'Shrinkage',
    },
    explain: {
      fit: 'A bar with six holes and a pin. The tightest hole the pin goes into shows the clearance your printer needs.',
      shrink: 'A cross of 100 × 100 mm. You measure it and Plateful makes up for the material’s shrinkage.',
    },
    value: {
      xy_hole_compensation: 'Clearance for fits',
      filament_shrink: 'Shrinkage compensation XY',
      filament_shrinkage_compensation_z: 'Shrinkage compensation Z',
    },
  },
};
