// Guided calibration (feature 3): helpers for the drawing and the values (backend: calibration.py, engine/calib.py).

/** The value of a profile key as the user reads it. */
export function formatValue(key, v) {
  if (v === null || v === undefined || v === '') return '–';
  if (key === 'enable_pressure_advance') return v ? '✓' : '–';
  if (key.startsWith('nozzle_temperature')) return `${Math.round(Number(v))} °C`;
  if (key === 'pressure_advance') return trim(Number(v), 4);
  if (key === 'filament_flow_ratio') return trim(Number(v), 3);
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

/** Band value for the list: PA with up to 4 digits, temperature in °C. */
export function bandValue(kind, v) {
  return kind === 'temp' ? `${v} °C` : trim(Number(v), 4);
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

/** The next test after `kind` in the recommended order that isn't done yet. */
export function nextTest(tests, kind) {
  const order = (tests ?? []).filter((x) => x.available).map((x) => x.kind);
  const i = order.indexOf(kind);
  return i >= 0 && i + 1 < order.length ? order[i + 1] : null;
}

function round(n) {
  return Math.round(n * 10) / 10;
}
