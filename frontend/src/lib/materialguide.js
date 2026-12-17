// Material guide (B4): which materials the More → Materials page shows, the signpost at its top, and the
// facts per material, all read from lib/materials.js (the same data the pre-print check uses).
// Guide values only; the filament profile stays in charge.
import { MATERIALS, materialKey } from './materials.js';

/** Materials with a card, in this order. */
export const GUIDE = ['PLA', 'PETG', 'ASA', 'ABS', 'TPU', 'PC', 'PA', 'PET-CF'];

/** Signpost: need → suggested materials (first = first choice). Text keys: materials.need_<id>. */
export const NEEDS = [
  { id: 'easy', pick: ['PLA'] },
  { id: 'outdoor', pick: ['ASA'] },
  { id: 'flexible', pick: ['TPU'] },
  { id: 'heat', pick: ['PETG', 'ASA', 'PC'] },
  { id: 'tough', pick: ['PETG', 'PA'] },
  { id: 'stiff', pick: ['PET-CF'] },
];

// plates from best to worst suggestion, textured as the safe default first (like betterBed)
const PLATE_ORDER = ['textured', 'shimmer', 'smooth', 'supertack', 'engineering', 'cool'];

/** Guide card for a filament type ("PETG HF", "PA6-CF" …); null if the guide has no card for it. */
export function guideKey(type) {
  const k = materialKey(type);
  return k && GUIDE.includes(k) ? k : null;
}

/**
 * Facts for one card:
 *   nozzle, bed: [low, high] °C
 *   plates:      { good: [...], glue: [...], avoid: [...] } in suggestion order
 *   enclosure:   'needed' | 'better' | 'no'
 *   dry:         [°C, h]; dryNeed: 'always' (takes up water fast) | 'often' | 'rarely'
 *   ams:         true / false (soft material: external spool)
 */
export function facts(key) {
  const m = MATERIALS[key];
  if (!m) return null;
  const by = (fit) => PLATE_ORDER.filter((p) => m.beds?.[p] === fit);
  return {
    key,
    nozzle: m.nozzle,
    bed: m.bed,
    plates: { good: by('good'), glue: by('ok'), avoid: by('bad') },
    enclosure: m.enclosure ?? 'no',
    dry: m.dry,
    dryNeed: m.damp === 'high' ? 'always' : m.damp === 'mid' ? 'often' : 'rarely',
    ams: m.ams !== false,
  };
}
