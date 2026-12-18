// Filament lanes set by hand (Klipper printers with a filament changer Klipper doesn't report), lib/lanes.js.
export default {
  printers: {
    lanes: 'Filament lanes',
    lanes_hint:
      "0 to 16, empty = automatic (one lane per extruder). For filament changers Plateful doesn't detect itself. The printer can't switch lanes: filament 1 comes from lane 1, filament 2 from lane 2, and so on.",
  },
  errors: {
    lane_order:
      "This printer can't switch lanes: filament 1 has to come from lane 1, filament 2 from lane 2, and so on.",
  },
  precheck: {
    lanes: "Filament {n} isn't in its own lane.",
    lanes_why:
      "This printer can't switch lanes. Filament 1 has to come from lane 1, filament 2 from lane 2, and so on, or the print won't start. Assign the lanes to match or move the spools.",
    fix_lanes: 'Match lanes to filaments',
  },
};
