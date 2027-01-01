// Pre-print check (B3): typical beginner mistakes for this print, each with a short reason and, where it can,
// a fix. Nothing here blocks a print; the card (components/PreCheck.svelte) only shows the list.
// Pure function, so every check can be tested on its own (precheck.test.js).
import { material, bedFit, betterBed } from './materials.js';
import { wrongLanes } from './lanes.js';

export const EXTERNAL = 254; // Bambu's external spool (vt_tray)

/**
 * ctx:
 *   printer:   {filamentSystem (capabilities.filament_system), enclosed, plates: [plate ids the printer has], fixedLanes (lanes set by hand, lanes.js),
 *              autoload (capabilities.filament_autoload: an unloaded tool with a spool in its feeder is loaded before the start)}
 *   plate:     chosen build plate ('textured', 'smooth', …)
 *   filaments: [{i, type, tool}] the filaments this print uses; tool = the slot's state
 *              ({index, label, loaded, detected, humidity_level (1 damp … 5 dry), humidity (%)}) or null
 *   tools:     the printer's usable slots (is there a spool on the external holder?)
 *   smart:     detect.js result ({supports, adhesion, footprint, height}) or null; smartOff: settings from the file
 *   basic:     {supports, adhesion}
 *   warnings:  result.warnings of the slice ([{code: 'orca', msg} | {code: 'nozzle_too_soft'} | {code: 'shared_slot', slots} | {code: 'profile_fallback', filaments}])
 * Returns [{id, key, vars, why, fix?, sticky?}], most important first. `key`/`why` are i18n keys under precheck.
 * `fix`: {plate} | {tool, filament} | {basic: {key: value}} | {lanes: true} (filament n → lane n). `sticky`: can't be hidden for good.
 * `warn`: a warning of the slicer, not a tip; still shows in experienced mode (lib/hints.js).
 */
export function precheck(ctx) {
  const out = [];
  for (const check of CHECKS) out.push(...check(ctx));
  return out;
}

const mats = (ctx) => (ctx.filaments ?? []).map((f) => ({ ...f, m: material(f.type) })).filter((f) => f.m);
const uniq = (xs) => [...new Set(xs)];

// the nozzle is too soft for a fibre filament (the server already holds the print for this)
export function checkNozzle(ctx) {
  return (ctx.warnings ?? []).some((w) => w.code === 'nozzle_too_soft')
    ? [{ id: 'nozzle', key: 'nozzle', why: 'nozzle_why', sticky: true }]
    : [];
}

// different colours on one slot and no spool swap (off, or the printer can't): all print in the loaded spool's colour
export function checkSharedSlot(ctx) {
  const w = (ctx.warnings ?? []).find((x) => x.code === 'shared_slot');
  if (!w?.slots?.length) return [];
  const label = (i) => (ctx.tools ?? []).find((t) => t.index === i)?.label ?? String(i + 1);
  const slots = w.slots.map((s) => label(s.tool)).join(', ');
  return [{ id: 'shared_slot', key: 'shared_slot', vars: { slots }, why: 'shared_slot_why', sticky: true, warn: true }];
}

// the printer has no profile for a loaded material (slice warning profile_fallback, backend catalog.filament_choice):
// sliced with a related material's profile (PET-CF → PETG-CF), or with nothing close at all with PLA's
export function checkProfileFallback(ctx) {
  const w = (ctx.warnings ?? []).find((x) => x.code === 'profile_fallback');
  const out = [];
  for (const kind of ['none', 'family']) {
    const fs = (w?.filaments ?? []).filter((f) => f.kind === kind);
    if (!fs.length) continue;
    const mat = uniq(fs.map((f) => f.material)).join(', ');
    const profile = uniq(fs.map((f) => f.profile)).join(', ');
    out.push({
      id: `profile_${kind}:${mat}`,
      key: `profile_${kind}`,
      vars: { mat, profile },
      why: `profile_${kind}_why`,
      ...(kind === 'none' ? { sticky: true, warn: true } : {}),
    });
  }
  return out;
}

// lanes set by hand: the printer can't switch them, filament n has to come from lane n (the start is refused otherwise)
export function checkLanes(ctx) {
  if (!ctx.printer?.fixedLanes) return [];
  const mapping = [];
  for (const f of ctx.filaments ?? []) mapping[f.i] = f.tool ? f.tool.index : -1;
  const wrong = wrongLanes(mapping);
  return wrong.length
    ? [
        {
          id: 'lanes',
          key: 'lanes',
          vars: { n: wrong.join(', ') },
          why: 'lanes_why',
          fix: { lanes: true },
          sticky: true,
        },
      ]
    : [];
}

/** Tools of this print without loaded filament (each once): {load: [labels the printer loads before the start],
 * missing: [labels without a spool, the start is refused]}. Only for printers that load by themselves (U1). */
export function unloadedTools(ctx) {
  const load = [],
    missing = [];
  if (!ctx.printer?.autoload) return { load, missing };
  const seen = new Set();
  for (const f of ctx.filaments ?? []) {
    const tl = f.tool;
    if (!tl || tl.loaded !== false || seen.has(tl.index)) continue;
    seen.add(tl.index);
    (tl.detected ? load : missing).push(tl.label);
  }
  return { load, missing };
}

// U1: a tool isn't loaded. With a spool in the feeder Plateful loads it before the start (a note); without one
// the start is refused (a warning)
export function checkAutoload(ctx) {
  const { load, missing } = unloadedTools(ctx);
  const out = [];
  if (missing.length) {
    const slot = missing.join(', ');
    out.push({
      id: `no_spool:${slot}`,
      key: 'no_spool',
      vars: { slot },
      why: 'no_spool_why',
      sticky: true,
      warn: true,
    });
  }
  if (load.length) {
    const slot = load.join(', ');
    out.push({ id: `autoload:${slot}`, key: 'autoload', vars: { slot }, why: 'autoload_why', sticky: true });
  }
  return out;
}

// the build plate doesn't suit the material: PETG/TPU weld onto smooth PEI, ABS & co. get too little heat on a Cool or
// SuperTack plate. Also the filaments whose profile marks the plate as unsuitable (slice warning bed_unsuitable: the
// server heats the bed to the filament's usual temperature instead of the profile's 0).
// the hottest bed Bambu uses on these plates for any filament (backend engine/bedtemps.py PLATE_MAX)
const PLATE_MAX = { cool: 45, supertack: 80 };

export function checkBed(ctx) {
  const plate = ctx.plate;
  if (!plate) return [];
  const flagged = (ctx.warnings ?? []).find((w) => w.code === 'bed_unsuitable' && w.plate === plate)?.filaments ?? [];
  const bad = mats(ctx).filter((f) => bedFit(f.type, plate) === 'bad' || flagged.includes(f.i));
  if (!bad.length) return [];
  const keys = uniq(bad.map((f) => f.m.key));
  const tooCold = bad.some((f) => f.m.bed?.[0] > (PLATE_MAX[plate] ?? Infinity));
  const types = uniq(mats(ctx).map((f) => f.type));
  const better = betterBed(types, ctx.printer?.plates);
  return [
    {
      id: `bed:${keys.join('+')}:${plate}`,
      key: 'bed',
      vars: { mat: keys.join(', '), plate },
      why: tooCold ? 'bed_why_cold' : plate === 'smooth' ? 'bed_why_stick' : 'bed_why_profile',
      fix: better && better !== plate ? { plate: better } : null,
    },
  ];
}

// soft filament (TPU) through the AMS: it kinks in the feeder; the external spool takes it straight
export function checkAms(ctx) {
  if (ctx.printer?.filamentSystem !== 'ams') return [];
  // one tap only for a single-colour print with a spool on the external holder (it can't be mixed with the AMS)
  const ext = (ctx.tools ?? []).some((t) => t.index === EXTERNAL);
  const single = (ctx.filaments ?? []).length === 1;
  return mats(ctx)
    .filter((f) => f.m.ams === false && f.tool && f.tool.index !== EXTERNAL)
    .map((f) => ({
      id: `ams:${f.m.key}`,
      key: 'ams',
      vars: { mat: f.m.key, slot: f.tool.label },
      why: 'ams_why',
      fix: ext && single ? { tool: EXTERNAL, filament: f.i } : null,
    }));
}

// ABS, ASA, PC, PA on a printer without a chamber: warps and cracks in a draught
export function checkEnclosure(ctx) {
  if (!ctx.printer || ctx.printer.enclosed) return [];
  const keys = uniq(
    mats(ctx)
      .filter((f) => f.m.enclosure === 'needed')
      .map((f) => f.m.key),
  );
  return keys.length
    ? [{ id: `enclosure:${keys.join('+')}`, key: 'enclosure', vars: { mat: keys.join(', ') }, why: 'enclosure_why' }]
    : [];
}

/** Is this AMS too damp for the material? Bambu's level: 1 = dampest … 5 = driest; or the percentage. */
export function tooDamp(tool, damp) {
  if (!tool || !damp) return false;
  const lvl = tool.humidity_level,
    pct = tool.humidity;
  if (damp === 'high') return (pct != null && pct >= 30) || (lvl != null && lvl <= 3);
  return (pct != null && pct >= 40) || (lvl != null && lvl <= 2);
}

// AMS humidity high for a material that takes up water (PETG, TPU, PA, PC): dry it first
export function checkDamp(ctx) {
  return mats(ctx)
    .filter((f) => tooDamp(f.tool, f.m.damp))
    .map((f) => ({
      id: `damp:${f.m.key}`,
      key: 'damp',
      vars: { mat: f.m.key, slot: f.tool.label, temp: f.m.dry[0], hours: f.m.dry[1] },
      why: 'damp_why',
    }));
}

// overhangs found but supports off
export function checkSupports(ctx) {
  const s = ctx.smart;
  if (!s || ctx.smartOff || s.supports === 'off' || ctx.basic?.supports !== 'off') return [];
  return [{ id: 'supports', key: 'supports', why: 'supports_why', fix: { basic: { supports: s.supports } } }];
}

// small or tall-and-narrow contact area: brim off is risky; tall ones also like it slower or lying down
export function checkStand(ctx) {
  const s = ctx.smart;
  if (!s || ctx.smartOff) return [];
  const foot = s.footprint || 0;
  const tall = foot > 0 && s.height >= 30 && s.height / Math.sqrt(foot) > 2.5;
  if (s.adhesion === 'on' && ctx.basic?.adhesion === 'off') {
    return [{ id: 'brim', key: tall ? 'brim_tall' : 'brim', why: 'brim_why', fix: { basic: { adhesion: 'on' } } }];
  }
  return tall ? [{ id: 'tall', key: 'tall', why: 'tall_why' }] : [];
}

// Orca's own warnings, in plain words; known ones by their message key, the rest as Orca says it
const ORCA = [
  [/^bed_temperature_too_high_than_filament$/, 'orca_bed_hot', (ctx) => !!ctx.printer?.enclosed],
  [/^not_support_traditional_timelapse$/, 'orca_timelapse'],
  [/^the_actual_nozzle_hrc/, null], // same as nozzle_too_soft
  [/floating/i, 'orca_floating'],
  [/empty layer/i, 'orca_empty'],
  [/thin wall|too thin/i, 'orca_thin'],
];

export function checkOrca(ctx) {
  const out = [];
  const seen = new Set();
  for (const w of ctx.warnings ?? []) {
    if (w.code !== 'orca' || !w.msg) continue;
    const hit = ORCA.find(([re]) => re.test(w.msg));
    if (hit && (!hit[1] || (hit[2] && !hit[2](ctx)))) continue;
    const key = hit ? hit[1] : 'orca_other';
    const id = `orca:${hit ? key : w.msg}`;
    if (seen.has(id)) continue;
    seen.add(id);
    const item = { id, key, vars: { msg: w.msg }, why: `${key}_why`, warn: true };
    if (key === 'orca_floating' && ctx.basic?.supports === 'off') item.fix = { basic: { supports: 'auto' } };
    out.push(item);
  }
  return out;
}

const CHECKS = [
  checkNozzle,
  checkProfileFallback,
  checkSharedSlot,
  checkLanes,
  checkAutoload,
  checkBed,
  checkAms,
  checkEnclosure,
  checkDamp,
  checkSupports,
  checkStand,
  checkOrca,
];
