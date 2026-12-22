// Filament lanes set by hand (printer settings) for Klipper printers whose filament changer Klipper doesn't
// report. Such a printer gets the G-code as sliced and can't switch lanes: filament n has to sit in lane n.
// Pure functions (lanes.test.js); the server refuses the start with `lane_order` all the same.

/** Does the printer need filament n in lane n? Only where lanes can be set by hand (capability manual_lanes,
 *  not the U1: it switches with MAP_TABLE) and are. */
export function fixedLanes(printer) {
  return !!printer?.capabilities?.manual_lanes && Number(printer?.settings?.lanes) > 0;
}

/** Filament numbers (1-based) whose lane isn't their own. mapping[i] = lane for filament i, -1 = unused. */
export function wrongLanes(mapping, used = null) {
  return (mapping ?? [])
    .map((m, i) => (m != null && m >= 0 && m !== i && (!used || used.includes(i)) ? i + 1 : null))
    .filter((n) => n != null);
}

/** Lane n for filament n where lane n has a filament set, else the lane already in mapping. */
export function ownLanes(mapping, tools) {
  const have = new Set((tools ?? []).map((t) => t.index));
  return (mapping ?? []).map((m, i) => (have.has(i) ? i : m));
}
