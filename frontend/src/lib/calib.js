// Guided calibration (feature 3): helpers for the drawing and the values (backend: calibration.py, engine/calib.py).

/** The value of a profile key as the user reads it. */
export function formatValue(key, v) {
  if (v === null || v === undefined || v === '') return '–';
  if (key === 'enable_pressure_advance') return v ? '✓' : '–';
  if (key.startsWith('nozzle_temperature')) return `${Math.round(Number(v))} °C`;
  if (key === 'pressure_advance') return trim(Number(v), 4);
  if (key === 'filament_flow_ratio') return trim(Number(v), 3);
  if (key === 'filament_retraction_length') return `${trim(Number(v), 2)} mm`;
  if (key === 'filament_retraction_speed') return `${trim(Number(v), 1)} mm/s`;
  if (key === 'filament_max_volumetric_speed') return `${trim(Number(v), 1)} mm³/s`;
  if (key === 'xy_hole_compensation') return `${trim(Number(v), 2)} mm`;
  return String(v);
}

function trim(n, digits) {
  if (!Number.isFinite(n)) return '–';
  return n.toFixed(digits).replace(/\.?0+$/, '') || '0';
}

/** Flow offset −0.015 → "−1.5 %", 0.02 → "+2 %". */
export function percent(offset) {
  const p = Math.round(offset * 1000) / 10;
  if (p === 0) return '±0 %';
  return `${p > 0 ? '+' : '−'}${String(Math.abs(p)).replace('.', ',')} %`;
}

/** Band value for the list: PA with up to 4 digits, temperature in °C, retraction in mm or mm/s, flow in mm³/s. */
export function bandValue(kind, v) {
  if (kind === 'temp') return `${v} °C`;
  if (kind === 'retract') return `${trim(Number(v), 2)} mm`;
  if (kind === 'retract_speed') return `${trim(Number(v), 1)} mm/s`;
  if (kind === 'mvs') return `${trim(Number(v), 2)} mm³/s`;
  return trim(Number(v), 4);
}

/** Height of a band as the ruler shows it: "0.4–1.4 mm" → numbers without trailing zeros. */
export function bandHeight(b) {
  return { a: trim(Number(b.z0), 1), b: trim(Number(b.z1), 1) };
}

/** Unit and input step of the adjustable range per test ("More" → "Adjust"). */
export const RANGE_INPUT = {
  pa: { unit: '', step: 0.001 },
  retract: { unit: 'mm', step: 0.05 },
  retract_speed: { unit: 'mm/s', step: 1 },
  mvs: { unit: 'mm³/s', step: 0.5 },
};

/** Clearance per side as written next to the holes of the tolerance test: 0.05 → "0.05 mm". */
export function clearance(v) {
  return `${trim(Number(v), 2)} mm`;
}

/**
 * Top view of the tolerance test (K2): the bar and its hexagon holes (corners left and right, as printed) in SVG
 * coordinates, y down. → { viewBox, w, h, holes: [{ n, clearance, cx, cy, r, points }], pin }
 */
export function fitView(layout, margin = 2) {
  const [w, h] = layout?.bar ?? [0, 0];
  const holes = (layout?.holes ?? []).map((x) => {
    const r = x.af / Math.sqrt(3); // circumradius of a hexagon with this width across flats
    const cx = round(x.x + margin);
    const cy = round(h - x.y + margin);
    const points = Array.from({ length: 6 }, (_, i) => {
      const a = (Math.PI / 3) * i;
      return `${round(cx + r * Math.cos(a))},${round(cy + r * Math.sin(a))}`;
    }).join(' ');
    return { n: x.n, clearance: x.clearance, cx, cy, r: round(r), points };
  });
  return { viewBox: `0 0 ${round(w + 2 * margin)} ${round(h + 2 * margin)}`, w: round(w), h: round(h), margin, holes, pin: layout?.pin ?? null };
}

/**
 * Top view of the flow plate: fields in SVG coordinates (y down = front of the bed at the bottom).
 * → { viewBox, fields: [{ n, x, y, w, h, offset }] }
 */
export function flowView(layout, margin = 4) {
  const fields = layout?.fields ?? [];
  if (!fields.length) return { viewBox: '0 0 1 1', fields: [] };
  const x0 = Math.min(...fields.map((f) => f.box[0])) - margin;
  const x1 = Math.max(...fields.map((f) => f.box[2])) + margin;
  const y0 = Math.min(...fields.map((f) => f.box[1])) - margin;
  const y1 = Math.max(...fields.map((f) => f.box[3])) + margin;
  return {
    viewBox: `0 0 ${round(x1 - x0)} ${round(y1 - y0)}`,
    fields: fields.map((f) => ({
      n: f.n, offset: f.offset,
      x: round(f.box[0] - x0), y: round(y1 - f.box[3]), w: round(f.box[2] - f.box[0]), h: round(f.box[3] - f.box[1]),
    })),
  };
}

/** Bands of a tower from the top down (as the printed tower stands in front of you). */
export function towerBands(layout) {
  return [...(layout?.bands ?? [])].sort((a, b) => b.z0 - a.z0);
}

/** Values that change (old → new) for the summary, in a fixed order. */
export function changes(oldValues, newValues) {
  return Object.keys(newValues ?? {}).map((k) => ({ key: k, old: oldValues?.[k], new: newValues[k] }));
}

/** The next test after `kind` in the recommended order (optional ones left out). */
export function nextTest(tests, kind) {
  const order = (tests ?? []).filter((x) => x.available && (!x.optional || x.kind === kind)).map((x) => x.kind);
  const i = order.indexOf(kind);
  return i >= 0 && i + 1 < order.length ? order[i + 1] : null;
}

function round(n) {
  return Math.round(n * 10) / 10;
}
