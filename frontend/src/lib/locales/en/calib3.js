// Calibration K2: fit (tolerance)
export default {
  adv: {
    f: {
      xy_hole_compensation: 'Hole compensation',
    },
  },
  errors: {
    fit_missing: 'There is no fit test for this material on this printer yet.',
  },
  calib: {
    pin: 'pin',
    hole: 'Hole {n}',
    pick_fit: 'Which hole does the pin still go into? Tap the tightest one.',
    pick_fit_hint: 'Push the hexagon pin out of the last hole and try the holes, from the loosest to the tightest. It should go in without force and turn. The number below a hole is the clearance per side.',
    fit_result: 'Clearance for fits: {v} per side',
    fit_save: 'Save',
    fit_saved: 'Saved: {v} clearance per side for {material} on {printer}.',
    fit_use: 'When designing: leave this much room per side so parts fit into each other. When printing a model you can use the value as hole compensation with “Use for this model”.',
    fit_now_sub: 'Clearance per side, from the fit test',
    fit_known: 'Measured: {v} clearance per side',
    fit_hint_title: 'Hole compensation from the fit test active',
    fit_offer: 'Fit test: {v} mm clearance for {material}',
    fit_offer_text: 'For parts that should fit into each other and are designed without clearance: holes get bigger by this value.',
    fit_take: 'Use for this model',
    fit_taken: 'Hole compensation taken for this model.',
    kind: {
      fit: 'Fit',
    },
    explain: {
      fit: 'A bar with six holes and a pin. The tightest hole the pin goes into shows the clearance your printer needs.',
    },
    value: {
      xy_hole_compensation: 'Clearance for fits',
    },
  },
};
