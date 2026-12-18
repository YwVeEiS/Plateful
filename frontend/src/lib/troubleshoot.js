// "Print failed" help (feature 2): the picture catalogue and how a suggestion is shown.
// The rules are in the backend (troubleshoot.py), the ids here must match its PROBLEMS.

/** Problems with their picture (public/trouble/<id>.svg) and the one question asked where it matters. */
export const PROBLEMS = [
  { id: 'stringing', question: ['between', 'everywhere'] },
  { id: 'warping' },
  { id: 'bed_adhesion', question: ['start', 'later'] },
  { id: 'first_layer' },
  { id: 'gaps' },
  { id: 'blobs' },
  { id: 'sagging' },
  { id: 'spaghetti' },
  { id: 'layer_shift' },
  { id: 'elephant_foot' },
  { id: 'supports_hard' },
  { id: 'zits' },
];

export const DETAILS = [...new Set(PROBLEMS.flatMap((p) => p.question ?? []))];

export function image(id) {
  return `trouble/${id}.svg`;
}

/** Picked problems → the body for POST /jobs/{id}/feedback. answers: {problem: detail}. */
export function problemsBody(picked, answers = {}) {
  return PROBLEMS.filter((p) => picked.includes(p.id)).map((p) => ({
    id: p.id,
    detail: (p.question && answers[p.id]) || null,
  }));
}

/** Problems that still need their question answered, in catalogue order. */
export function openQuestions(picked, answers = {}) {
  return PROBLEMS.filter((p) => picked.includes(p.id) && p.question && !answers[p.id]);
}

// basic settings: label and value texts from the print page
const BASIC = { quality: 'q', supports: 's', adhesion: 'a' };

/** Name of the setting a suggestion changes. */
export function fieldLabel(t, field) {
  if (BASIC[field]) return t(`print.${field}`);
  return t(`adv.f.${field}`);
}

function num(v) {
  if (typeof v !== 'number') return v;
  return Number.isInteger(v) ? String(v) : String(Math.round(v * 1000) / 1000);
}

/** One value as shown: "210 °C", "1.2 mm", "Automatisch", "Hinten". */
export function valueText(t, field, v, unit, fmt = num) {
  if (v === null || v === undefined || v === '') return '–';
  if (BASIC[field]) return t(`print.${BASIC[field]}.${v}`);
  if (field === 'seam_position') return t(`adv.opt.seam_position.${v}`);
  if (field === 'filament_flow_ratio') return fmt(v);
  return unit ? `${fmt(v)} ${unit}` : fmt(v);
}

/** "Düse: 220 °C → 210 °C" */
export function changeText(t, s, fmt) {
  return `${fieldLabel(t, s.field)}: ${valueText(t, s.field, s.before, s.unit, fmt)} → ${valueText(t, s.field, s.after, s.unit, fmt)}`;
}

/** Suggestions grouped per problem in the order the problems were picked: [{problem, main, tips}]. */
export function grouped(feedback) {
  if (!feedback) return [];
  return (feedback.problems || []).map((p) => {
    const own = (feedback.suggestions || []).filter((s) => s.problem === p.id);
    return {
      problem: p.id,
      detail: p.detail,
      main: own.find((s) => s.scope !== 'tip') || null,
      tips: own.filter((s) => s.scope === 'tip'),
    };
  });
}

/** Locale keys the catalogue needs (for the completeness test). */
export function localeKeys() {
  const keys = [];
  for (const p of PROBLEMS) {
    keys.push(`trouble.p.${p.id}`, `trouble.p_hint.${p.id}`);
    if (p.question) {
      keys.push(`trouble.question.${p.id}`);
      for (const d of p.question) keys.push(`trouble.detail.${d}`);
    }
  }
  return keys;
}
