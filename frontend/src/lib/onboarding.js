// Setup assistant (components/onboarding/): which steps there are, where to go next, what a step needs.
// Kept free of Svelte so it can be tested with node --test.

export const STEPS = ['search', 'connect', 'check', 'plate', 'test', 'done'];

/** Number of the step for "step n of total" (done is not counted). */
export function stepNumber(step) {
  return Math.max(0, STEPS.indexOf(step)) + 1;
}
export const TOTAL = STEPS.length - 1;

export function nextStep(step) {
  const i = STEPS.indexOf(step);
  return i < 0 ? 'search' : STEPS[Math.min(i + 1, STEPS.length - 1)];
}

export function prevStep(step) {
  const i = STEPS.indexOf(step);
  // back from "check" goes to the search: the printer is already connected, connecting again makes no sense
  if (step === 'check') return 'search';
  return i <= 0 ? 'search' : STEPS[i - 1];
}

/**
 * Where to continue: saved state from the server ({step, printer_id, done}) and the printers there are.
 * Steps after "connect" need the printer; without it the assistant starts at the search.
 * "connect" without a picked hit (that one is not saved) also starts at the search.
 */
export function resume(saved, printers = []) {
  const step = STEPS.includes(saved?.step) ? saved.step : 'search';
  const id = saved?.printer_id ?? null;
  const exists = id != null && printers.some((p) => p.id === id);
  if (step === 'done') return { step: 'search', printerId: exists ? id : null };
  if (step === 'search' || step === 'connect') return { step: 'search', printerId: null };
  return exists ? { step, printerId: id } : { step: 'search', printerId: null };
}

/** Is the hit one of the printers already set up? Returns its id. */
export function knownPrinter(hit, printers = []) {
  const p = printers.find((x) => x.host === hit.host || (hit.serial && x.serial === hit.serial));
  return p ? p.id : null;
}

/**
 * What the connect step asks for:
 *  'none'      Klipper/U1: nothing, connect right away
 *  'bambu_lan' Bambu that is not in LAN mode yet: instructions first
 *  'bambu'     Bambu: access code (serial from the search)
 *  'prusa'     PrusaLink: password
 *  'anycubic_lan' Anycubic that is not in LAN Mode yet: instructions first
 *  'anycubic'  Anycubic in LAN Mode: nothing to enter (experimental)
 */
export function connectKind(hit) {
  if (hit?.protocol === 'bambu') return hit.lan_mode === false ? 'bambu_lan' : 'bambu';
  if (hit?.protocol === 'prusalink') return 'prusa';
  if (hit?.protocol === 'anycubic') return hit.lan_mode === false ? 'anycubic_lan' : 'anycubic';
  return 'none';
}

/** Bambu access code: 8 characters (digits/letters) as shown on the printer. */
export function validAccessCode(code) {
  return /^[A-Za-z0-9]{8}$/.test((code ?? '').trim());
}

/** Merge two search runs (second run adds what the first missed), one entry per host. */
export function mergeHits(a = [], b = []) {
  const out = new Map();
  for (const h of [...a, ...b]) {
    const have = out.get(h.host);
    if (!have) out.set(h.host, { ...h });
    else for (const [k, v] of Object.entries(h)) if (have[k] == null && v != null) have[k] = v;
  }
  return [...out.values()];
}

/** A slot with a known filament: loaded and material known. */
export function slotKnown(tool) {
  return !!tool && tool.loaded !== false && !tool.empty && !!tool.type;
}

/** Slots that need "set filament": loaded, but the printer does not know what is in it. */
export function unknownSlots(tools = []) {
  return tools.filter((t) => t.loaded !== false && !t.empty && !t.type);
}

/** Filament for the test print: the first slot with a known filament (index), otherwise null. */
export function firstLoadedSlot(tools = []) {
  const t = tools.find(slotKnown);
  return t ? t.index : null;
}

/** Plate to preselect: the printer's setting, otherwise the model's default, otherwise the first one. */
export function defaultPlate(printer, model) {
  const plates = model?.plates ?? [];
  const own = printer?.settings?.plate;
  if (own && plates.includes(own)) return own;
  if (model?.default_plate && plates.includes(model.default_plate)) return model.default_plate;
  return plates[0] ?? null;
}

/**
 * State of the test print from its job and the printer:
 * null (nothing sent yet) | 'sending' | 'printing' | 'finished' | 'failed'.
 * The printer alone is not enough: it may still report "finished" from the print before.
 */
export function testPrintState(job, printer) {
  if (!job) return null;
  if (job.status === 'queued' || job.status === 'sending') return 'sending';
  if (job.status === 'done') return 'finished';
  if (job.status === 'failed' || job.status === 'cancelled') return 'failed';
  const s = printer?.state?.status;
  if (s === 'finished') return 'finished';
  if (s === 'error') return 'failed';
  return 'printing';
}
