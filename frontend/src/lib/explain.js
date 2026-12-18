// Explanations for the settings (locales/<lang>/explain.js): which parts a field has, in display order.
export const PARTS = ['what', 'when', 'effect', 'example'];

/** Parts of the explanation for an Orca key: [{ part, text }]; empty if there is none. t = i18n t().
 * base = where the texts are (purpose.help for the basic settings). */
export function explainParts(key, t, base = 'explain.f') {
  const out = [];
  for (const part of PARTS) {
    const k = `${base}.${key}.${part}`;
    const text = t(k);
    if (text && text !== k) out.push({ part, text });
  }
  return out;
}

/** Whether a field has an explanation (at least "what it does"). */
export function hasExplain(key, t) {
  const k = `explain.f.${key}.what`;
  return t(k) !== k;
}
