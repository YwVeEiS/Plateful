// "What does this message mean?" (B2): turns GET /printers/{id}/explain into what the printer card shows.
// Bambu: text from the HMS files (backend), steps by topic, link to the Bambu wiki.
// Klipper: key from the backend, text and steps in locales/<lang>/errors.js. Unknown: raw text as before.

/** Topics of HMS codes (backend errors._topic) and Klipper keys (backend errors.KLIPPER), each with texts. */
export const TOPICS = ['nozzle_heater', 'bed_heater', 'fan', 'plate', 'motion', 'ams', 'camera', 'general'];
export const KLIPPER = [
  'thermal_runaway',
  'heater_not_heating',
  'thermistor',
  'move_out_of_range',
  'must_home',
  'extrude_cold',
  'extrude_too_long',
  'probe',
  'endstop',
  'driver',
  'mcu',
  'filament_runout',
];
export const MAX_STEPS = 3;

function steps(t, base) {
  const out = [];
  for (let i = 1; i <= MAX_STEPS; i++) {
    const key = `${base}.s${i}`;
    const s = t(key);
    if (s !== key) out.push(s);
  }
  return out;
}

/** Klipper heater name → readable: extruder → Düse, extruder1 → Düse 2, heater_bed → Heizbett. */
export function heaterName(t, h) {
  const m = /^extruder(\d*)$/.exec(h || '');
  if (m) return m[1] ? t('report.heater.nozzle_n', { n: Number(m[1]) + 1 }) : t('report.heater.nozzle');
  if (h === 'heater_bed') return t('report.heater.bed');
  return h || '';
}

/** "0300_0200_0001_0001" → "0300-0200-0001-0001" (as the printer's display shows it). */
export function codeText(display) {
  return String(display || '').replace(/_/g, '-');
}

/**
 * items from the backend → { text, steps, wiki, code, more } or null (nothing to explain: show raw text).
 * own(code): Plateful's own text for a print_error (printers.bambu.<code>), if any.
 */
export function reportView(t, items, own = () => null) {
  const known = (items ?? []).filter((i) => i.kind === 'hms' || i.kind === 'print_error' || i.kind === 'klipper');
  if (!known.length) return null;
  const first = known[0];
  const text = (i) => {
    if (i.kind === 'klipper') {
      const p = { ...i.params };
      if (p.heater) p.heater = heaterName(t, p.heater);
      return t(`report.klipper.${i.key}.text`, p);
    }
    return (
      (i.kind === 'print_error' && own(i.code)) || i.text || t('printers.reports_code', { code: codeText(i.display) })
    );
  };
  if (first.kind === 'klipper') {
    return {
      text: text(first),
      steps: steps(t, `report.klipper.${first.key}`),
      wiki: null,
      code: null,
      raw: first.raw,
      more: known.slice(1).map(text),
    };
  }
  return {
    text: text(first),
    steps: steps(t, `report.topic.${TOPICS.includes(first.topic) ? first.topic : 'general'}`),
    wiki: first.wiki || null,
    code: codeText(first.display),
    raw: null,
    more: known.slice(1).map(text),
  };
}
