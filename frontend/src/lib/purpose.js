// Purpose chips over the basic settings (B8): shortcuts that set the existing values, no state of their own.
// Texts in locales/<lang>/purpose.js. "decor" also sends finish: 'decor' (catalog.basic_overrides: seam at
// the back, ironing on top); "outdoor" suggests ASA when the material isn't ASA.
import { materialKey } from './materials.js';

export const PURPOSES = {
  decor: { quality: 'fine', strength: 'light', finish: 'decor' },
  part: { quality: 'standard', strength: 'strong' },
  test: { quality: 'fast', strength: 'light' },
  outdoor: { quality: 'standard', strength: 'strong', material: 'ASA' },
};

// basic settings with a help sheet (purpose.help.<key>.{what,when,effect,example})
export const HELP = ['quality', 'strength', 'supports', 'adhesion', 'bed'];

/** Whether the basic settings are exactly what the purpose sets. withQuality = false when an own process
 * profile picks the quality (the quality control is hidden then). */
export function matches(id, basic, withQuality = true) {
  const p = PURPOSES[id];
  if (!p || !basic) return false;
  return (
    (!withQuality || basic.quality === p.quality) &&
    basic.strength === p.strength &&
    (basic.finish ?? null) === (p.finish ?? null)
  );
}

/** Apply a purpose to the basic settings (in place). */
export function applyPurpose(id, basic, withQuality = true) {
  const p = PURPOSES[id];
  if (!p) return basic;
  if (withQuality) basic.quality = p.quality;
  basic.strength = p.strength;
  if (p.finish) basic.finish = p.finish;
  else delete basic.finish;
  return basic;
}

/** What the purpose changes, as [{ key, params }] for t(`purpose.change.${key}`, params). t = i18n t(). */
export function changes(id, t, withQuality = true) {
  const p = PURPOSES[id];
  if (!p) return [];
  const out = [];
  if (withQuality) out.push({ key: 'quality', params: { v: t(`print.q.${p.quality}`) } });
  out.push({ key: 'strength', params: { v: t(`print.st.${p.strength}`) } });
  if (p.finish) out.push({ key: p.finish, params: {} });
  return out;
}

/** ASA suggestion for "outdoor": the material it suggests, or null when every used material already fits. */
export function suggestMaterial(id, types) {
  const want = PURPOSES[id]?.material;
  if (!want) return null;
  const used = (types ?? []).filter(Boolean);
  return used.length && used.every((x) => materialKey(x) === want) ? null : want;
}
