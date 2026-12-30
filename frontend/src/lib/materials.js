// Material and build plate knowledge as data: the pre-print check (lib/precheck.js) and later the material
// guide (B4) read it. Guide values only; the filament profile stays in charge of temperatures.
//
// Per material:
//   beds:      plate → 'good' | 'ok' | 'bad' (missing = no opinion). 'bad' = a real risk (sticks too hard and
//              tears the surface, or the plate can't get hot enough); 'ok' = works, mostly with glue stick.
//   enclosure: 'needed' (warps or cracks in a draught), 'better' (helps), null (open is fine, PLA even prefers it)
//   dry:       [°C, hours] in a dryer, null = not hygroscopic enough to mention
//   damp:      how quickly it takes up water: 'high' (PA, PVA, TPU), 'mid' (PETG, PC …), null
//   ams:       false = not through the AMS (soft, kinks in the feeder); true = fine
//   flexible:  soft material (TPU/TPE)
//   nozzle, bed: typical temperatures [low, high] in °C
export const MATERIALS = {
  PLA: {
    beds: { textured: 'good', smooth: 'good', shimmer: 'good', supertack: 'good', cool: 'good', engineering: 'ok' },
    enclosure: null,
    dry: [50, 8],
    damp: null,
    ams: true,
    nozzle: [190, 230],
    bed: [55, 65],
  },
  PETG: {
    beds: { textured: 'good', smooth: 'bad', shimmer: 'good', supertack: 'good', cool: 'bad', engineering: 'ok' },
    enclosure: null,
    dry: [65, 8],
    damp: 'mid',
    ams: true,
    nozzle: [230, 260],
    bed: [70, 85],
  },
  TPU: {
    beds: { textured: 'good', smooth: 'bad', shimmer: 'good', supertack: 'bad', cool: 'ok', engineering: 'ok' },
    enclosure: null,
    dry: [55, 8],
    damp: 'high',
    ams: false,
    flexible: true,
    nozzle: [210, 240],
    bed: [35, 50],
  },
  ABS: {
    beds: { textured: 'good', smooth: 'ok', shimmer: 'good', supertack: 'bad', cool: 'bad', engineering: 'good' },
    enclosure: 'needed',
    dry: [80, 6],
    damp: null,
    ams: true,
    nozzle: [240, 270],
    bed: [90, 105],
  },
  ASA: {
    beds: { textured: 'good', smooth: 'ok', shimmer: 'good', supertack: 'bad', cool: 'bad', engineering: 'good' },
    enclosure: 'needed',
    dry: [80, 6],
    damp: null,
    ams: true,
    nozzle: [240, 270],
    bed: [90, 105],
  },
  PC: {
    beds: { textured: 'good', smooth: 'ok', shimmer: 'good', supertack: 'bad', cool: 'bad', engineering: 'good' },
    enclosure: 'needed',
    dry: [80, 8],
    damp: 'mid',
    ams: true,
    nozzle: [260, 290],
    bed: [100, 115],
  },
  PA: {
    beds: { textured: 'ok', smooth: 'ok', shimmer: 'ok', supertack: 'bad', cool: 'bad', engineering: 'good' },
    enclosure: 'needed',
    dry: [80, 12],
    damp: 'high',
    ams: true,
    nozzle: [260, 290],
    bed: [80, 100],
  },
  'PET-CF': {
    beds: { textured: 'good', smooth: 'ok', shimmer: 'good', supertack: 'good', cool: 'bad', engineering: 'good' },
    enclosure: 'better',
    dry: [80, 8],
    damp: 'mid',
    ams: true,
    nozzle: [260, 290],
    bed: [70, 90],
  },
  PVA: {
    beds: { textured: 'good', smooth: 'good', shimmer: 'good', cool: 'good', engineering: 'ok' },
    enclosure: null,
    dry: [55, 8],
    damp: 'high',
    ams: true,
    nozzle: [210, 230],
    bed: [45, 60],
  },
};

// names printers and profiles use → our key (longest first: "PETG" before "PET", "PCTG" before "PC")
const ALIASES = [
  ['PET-CF', 'PET-CF'],
  ['PETCF', 'PET-CF'],
  ['PET-GF', 'PET-CF'],
  ['PCTG', 'PETG'],
  ['PETG', 'PETG'],
  ['PET', 'PETG'],
  ['PLA', 'PLA'],
  ['TPU', 'TPU'],
  ['TPE', 'TPU'],
  ['PEBA', 'TPU'],
  ['ABS', 'ABS'],
  ['ASA', 'ASA'],
  ['PC', 'PC'],
  ['PAHT', 'PA'],
  ['PPA', 'PA'],
  ['PA', 'PA'],
  ['NYLON', 'PA'],
  ['PVA', 'PVA'],
  ['BVOH', 'PVA'],
];

/** Our material key for a filament type such as "PETG HF", "PLA Basic", "PA6-CF", "TPU 95A"; null if unknown. */
export function materialKey(type) {
  const m = String(type || '')
    .toUpperCase()
    .trim()
    .replace(/\s+/g, ' ');
  if (!m) return null;
  for (const [prefix, key] of ALIASES) if (m.startsWith(prefix)) return key;
  return null;
}

export function material(type) {
  const k = materialKey(type);
  return k ? { key: k, ...MATERIALS[k] } : null;
}

/** How well a plate suits a material: 'good' | 'ok' | 'bad' | null (unknown material or plate). */
export function bedFit(type, plate) {
  return material(type)?.beds?.[plate] ?? null;
}

/** The plate to suggest instead: the first 'good' one the printer has, textured as the safe default first. */
export function betterBed(types, plates) {
  const order = ['textured', 'shimmer', 'engineering', 'supertack', 'smooth', 'cool'];
  const avail = order.filter((p) => (plates ?? []).includes(p));
  return avail.find((p) => types.every((x) => (bedFit(x, p) ?? 'good') === 'good')) ?? null;
}

// what each plate is good for (plate recommendation in the explanation)
export const BED_LOOK = { textured: 'safe', smooth: 'glossy', shimmer: 'effect' };

// printers with a closed chamber, by words in the model name (like troubleshoot.py)
const ENCLOSED = ['p1s', 'x1', 'x1c', 'x1e', 'core one', 'k1', 'k2', 'h2d', 'h2s', 'ad5m pro', 'qidi'];

/** Does this printer have a closed chamber? model: catalog entry ({label, machine}) or the model id. */
export function enclosed(modelId, model) {
  const name = `${model?.label ?? ''} ${model?.machine ?? ''} ${modelId ?? ''}`.toLowerCase().replace(/_/g, ' ');
  return ENCLOSED.some((w) => name.includes(w));
}
