// Rules of the print setup (pages/PrintSetup.svelte) as pure functions, tested in printsetup.test.js. The draft
// itself (state, derived values, effects) lives in printsetup.svelte.js and calls these.

/** Build plate (mm) when the printer profile doesn't say. */
export const DEFAULT_BED = 256;
const BUSY = ['printing', 'paused', 'preparing'];
// materials that warp: suggest a brim (smart settings)
const WARP = ['ABS', 'ASA', 'PC', 'PA', 'NYLON', 'PPS'];

// --- What the printer can do ------------------------------------------------------------

/** Capabilities of a printer: /api/printers delivers them per printer (connected state included), the catalog
 *  per model as a printer of it would have before it's connected (backend: manager.capabilities_for). */
export function capsOf(printer, catalogModel) {
  return printer?.capabilities ?? catalogModel?.capabilities ?? {};
}

/** Side of the square build plate the 3D view and the cut use (mm). */
export function bedOf(caps) {
  const b = caps?.bed_size;
  return Array.isArray(b) && b.length && b.every((x) => Number(x) > 0) ? Math.max(...b.map(Number)) : DEFAULT_BED;
}

/** Bed levelling / timelapse switches at the start (Bambu, U1); other printers start plainly. */
export function hasStartOptions(caps) {
  return !!(caps?.bed_level_option || caps?.timelapse_option);
}

/** X1 (lidar): the printer can measure flow dynamics (pressure advance) itself at the start. */
export function autoFlowOf(caps) {
  return !!caps?.auto_flow_dynamics;
}

/** Start options sent with a job. flow_cali only where the printer can measure it (missing = off). */
export function startOptions(caps, options) {
  const out = { bed_level: options.bed_level, timelapse: options.timelapse };
  if (autoFlowOf(caps)) out.flow_cali = options.flow_cali;
  return out;
}

export function printerBusy(printer) {
  return BUSY.includes(printer?.state?.status);
}

/** A finished print may still be on the plate: ask before printing again. */
export function plateNeedsConfirm(printer, action, confirmed) {
  return action === 'print' && printer?.state?.status === 'finished' && !printer.plate_clear && !confirmed;
}

/** Name of the print that is (or was) on the printer, without extension and copy number. */
export function finishedJobName(state) {
  return (state?.job_name || state?.job_file || '').replace(/\.(gcode\.3mf|gcode|3mf)$/i, '').replace(/_\d+$/, '');
}

// --- Choosing a printer -----------------------------------------------------------------

/** Preselected printer: the last used one, otherwise a free one, otherwise one online, otherwise the first. */
export function preselectPrinter(printers, lastId) {
  return (
    printers.find((x) => x.id === lastId && x.state?.status !== 'offline') ||
    printers.find((x) => x.state?.status === 'idle') ||
    printers.find((x) => x.state?.status !== 'offline') ||
    printers[0]
  );
}

export const isSys = (v) => typeof v === 'string' && v.startsWith('sys:');

/** Another printer was chosen: its bed type, levelling on, flow calibration off, and no Orca profiles of the
 *  previous printer (they belong to one printer). Unchanged values keep their identity. */
export function resetForPrinter({ processProfile, filProfiles }, printer, catalogModel) {
  return {
    plateType: printer?.settings?.plate ?? catalogModel?.default_plate ?? 'textured',
    bed_level: true,
    flow_cali: false,
    processProfile: isSys(processProfile) ? null : processProfile,
    filProfiles: filProfiles.some(isSys) ? filProfiles.map((v) => (isSys(v) ? null : v)) : filProfiles,
  };
}

// --- Settings ---------------------------------------------------------------------------

/** Basic settings: quality and strength are remembered (raw = the stored JSON); supports and brim come from the
 *  model (smart settings) or the user. */
export function basicFrom(raw) {
  const b = { quality: 'standard', supports: 'off', adhesion: 'auto', strength: 'normal' };
  try {
    const saved = JSON.parse(raw || '{}');
    if (saved.quality) b.quality = saved.quality;
    if (saved.strength) b.strength = saved.strength;
    if (saved.finish === 'decor') b.finish = saved.finish;
  } catch {
    /* egal */
  }
  return b;
}

/** What of the basic settings is remembered for the next print. */
export function basicToSave(basic) {
  return JSON.stringify({ quality: basic.quality, strength: basic.strength, finish: basic.finish });
}

/** Own profiles are ids (numbers), Orca's "sys:<name>": the ids per filament, null where none. */
export function profileIds(profiles, count) {
  return Array.from({ length: count }, (_, i) => (typeof profiles[i] === 'number' ? profiles[i] : null));
}

/** Orca profile names per filament, null where none. */
export function profileNames(profiles, count) {
  return Array.from({ length: count }, (_, i) => (isSys(profiles[i]) ? profiles[i].slice(4) : null));
}

/** First warping material among the types, for the brim suggestion. */
export function warpType(types) {
  return types.map((x) => (x || '').toUpperCase()).find((x) => WARP.some((w) => x.startsWith(w))) ?? null;
}

/** Brim suggestion: the shape's (small footprint) or the material's. */
export function smartAdhesion(smart, warp) {
  return smart ? (smart.adhesion === 'on' || warp ? 'on' : 'auto') : null;
}

/** "Something went wrong" help applies its suggestion: the settings after it (manual: picked by hand). */
export function applyNext({ basic, advanced, advancedOn, manual }, n) {
  const out = { basic: { ...basic, ...n.basic }, advanced, advancedOn, manual: { ...manual } };
  for (const k of Object.keys(n.basic || {})) if (k in out.manual) out.manual[k] = true;
  if (Object.keys(n.advanced || {}).length) {
    out.advanced = { ...advanced, ...n.advanced };
    out.advancedOn = true;
  }
  return out;
}

// --- Filaments and mapping --------------------------------------------------------------

/** Mixed colours of existing, different filaments (only those are sent). */
export function validMixes(mixes, count) {
  return mixes.filter((m) => m.a !== m.b && m.a <= count && m.b <= count);
}

/** Highest filament number a mixed colour needs. */
export function mixNeed(mixes) {
  return Math.max(0, ...mixes.flatMap((m) => [m.a, m.b]));
}

/** Whole model in a mixed colour ('m1' …), if that mix exists. */
export function baseFilament(baseFil, mixCount) {
  return baseFil && Number(baseFil.slice(1)) <= mixCount ? baseFil : null;
}

/** Colours the chosen plates really use. 3MF projects often list all filaments of the project or AMS, even if
 *  the object is single-colour. Unknown (painted, no info) or painted here: all. */
export function shownFilaments({ count, baseCount, plates, chosen, painted, partsKey, partsMax, mixes }) {
  const all = Array.from({ length: count }, (_, i) => i);
  if (painted) return all;
  const set = new Set();
  for (const idx of chosen) {
    const pl = plates.find((x) => x.index === idx);
    if (!pl?.filaments) return all;
    for (const i of pl.filaments) set.add(i);
  }
  for (let i = baseCount; i < count; i++) set.add(i);
  if (partsKey) for (let i = 0; i < partsMax; i++) set.add(i);
  for (const m of mixes) {
    set.add(m.a - 1);
    set.add(m.b - 1);
  }
  const out = all.filter((i) => set.has(i));
  return out.length ? out : all;
}

/** Tools changed (spool swapped) or filaments added/removed: the mapping that fits. auto() maps all anew.
 *  Returns the same array when it still fits. */
export function fitMapping(mapping, count, tools, auto) {
  const valid = new Set(tools.map((x) => x.index));
  if (mapping.some((m) => tools.length && !valid.has(m))) return auto();
  if (mapping.length === count) return mapping;
  // painted colours added/removed: keep the existing mapping
  if (mapping.length && mapping.length < count) return [...mapping, ...auto().slice(mapping.length)];
  if (mapping.length > count && count) return mapping.slice(0, count);
  return auto();
}

/** Hidden filaments run with the first visible one (Orca needs a profile for each); one that becomes visible
 *  (mixed colour, part) gets a tool of its own, a free one if possible. usable() = the printer's usable tools,
 *  match(i, free) = the best of the free tools for filament i. Returns the same array when nothing changes. */
export function followShown(mapping, shown, prevShown, usable, match) {
  let m = mapping;
  if (prevShown && shown.length > prevShown.length) {
    const taken = new Set(prevShown.map((i) => m[i]));
    m = [...m];
    for (const i of shown) {
      if (prevShown.includes(i)) continue;
      const free = usable().filter((x) => !taken.has(x.index) && x.index !== 254);
      const pick = free.length ? match(i, free) : m[i];
      m[i] = pick;
      taken.add(pick);
    }
  }
  if (shown.length < mapping.length) {
    const v = m[shown[0]];
    if (m.some((x, i) => !shown.includes(i) && x !== v)) m = m.map((x, i) => (shown.includes(i) ? x : v));
  }
  return m;
}

// --- Print again ------------------------------------------------------------------------

/** Profiles of an earlier slice (its params): own ids, Orca's as "sys:<name>" (these win). */
export function againProfiles(p, processProfile, filProfiles) {
  let pp = processProfile;
  let fp = filProfiles;
  if (p.profiles?.process?.id) pp = p.profiles.process.id;
  if (p.profiles?.filaments) {
    fp = [];
    for (const [i, info] of Object.entries(p.profiles.filaments)) fp[Number(i)] = info.id;
  }
  if (p.system_profiles?.process) pp = 'sys:' + p.system_profiles.process;
  if (p.system_profiles?.filaments) {
    fp = [...fp];
    for (const [i, name] of Object.entries(p.system_profiles.filaments)) fp[Number(i)] = 'sys:' + name;
  }
  return { processProfile: pp, filProfiles: fp };
}

/** Mapping of an earlier slice, with other slots from the link (slots = "<filament>:<slot>,…"); null when it
 *  doesn't fit the printer's usable slots (valid) any more. */
export function againMapping(mapping, baseCount, valid, slots) {
  if (!Array.isArray(mapping) || mapping.length < baseCount) return null;
  const m = mapping.slice(0, baseCount);
  for (const pair of String(slots || '').split(',')) {
    const [i, slot] = pair.split(':').map(Number);
    if (Number.isInteger(i) && i >= 0 && i < m.length && valid.has(slot)) m[i] = slot;
  }
  return m.every((x) => valid.has(x)) ? m : null;
}

// --- Slicing ----------------------------------------------------------------------------

/** Describes the settings a slice was made with: another key means the result is stale. */
export function sliceKey(d) {
  return JSON.stringify({
    printerId: d.printerId,
    useCreator: d.useCreator,
    plates: [d.plate, ...d.morePlates].sort((a, b) => a - b),
    mapping: d.mapping,
    basic: d.basic,
    plateType: d.plateType,
    advanced: d.advancedOn ? d.advanced : {},
    processProfile: d.processProfile,
    filProfileIds: d.filProfileIds,
    filNames: d.filNames,
    edit: d.edit,
    extraEdits: d.extraEdits,
    paintVersion: d.paint ? d.paintVersion : 0,
    partsKey: d.partsKey,
    mixes: d.validMixes,
    baseFil: d.baseFil,
    swap: d.swap,
  });
}

export const sliceEnded = (status) => ['done', 'failed', 'cancelled'].includes(status);

/** Error code of a failed slice (its error is JSON with a code, or something else). */
export function sliceErrorCode(slice) {
  let e = null;
  try {
    e = JSON.parse(slice.error);
  } catch {
    /* egal */
  }
  return e?.code || 'slice_failed';
}
