// @ts-check
// Printer logic of the printer card and page (E8): what the printer can do (capabilities, D4), state and
// stage texts, temperatures, filament slots, cameras and the last jobs. Pure functions (printer.test.js);
// texts come through `t` (lib/i18n.svelte.js), so they can be tested without the store.
//
// Capabilities come from the backend (/api/printers, live channel, /api/catalog per model): see CAPABILITIES in
// backend/app/printers/base.py and docs/adding-a-printer.md. Ask these here, not `protocol` or model ids.
// Types: lib/types.js (mirrors backend/app/printers/types.py), checked by svelte-check.

/** @typedef {import('./types.js').Printer} Printer */
/** @typedef {import('./types.js').PrinterState} PrinterState */
/** @typedef {import('./types.js').Capabilities} Capabilities */
/** @typedef {import('./types.js').Tool} Tool */
/** @typedef {import('./types.js').Temp} Temp */
/** @typedef {import('./types.js').Refill} Refill */
/** @typedef {import('./types.js').Translate} Translate */

export const BUSY = ['printing', 'paused', 'preparing'];
export const EXTERNAL = 254; // Bambu's external spool (vt_tray)

/** What a printer can do when the backend says nothing (as in CAPABILITIES of base.py). @type {Capabilities} */
export const DEFAULT_CAPS = {
  can_remap: false,
  bed_level_option: false,
  timelapse_option: false,
  timelapse_default: true,
  manual_lanes: false,
  filament_system: null,
  spool_link: false,
  plateful_books_usage: false,
  rfid_vendor: null,
  skip_objects: null,
  temp_control: false,
  fan_control: null,
  speed_levels: 0,
  jog: false,
  gcode_console: null,
  macros: false,
  filament_load: false,
  filament_unload: null,
  timelapses: false,
  experimental: null,
  filament_swap: null,
  bed_size: null,
  gcode_flavor: null,
  auto_flow_dynamics: false,
  tool_offset: false,
  bed_mesh: false,
};

/** The printer's capabilities (connected state included), defaults where the backend says nothing.
 *  @param {Printer | null | undefined} printer
 *  @returns {Capabilities} */
export function caps(printer) {
  return { ...DEFAULT_CAPS, ...(printer?.capabilities ?? {}) };
}

/** Capabilities for another model of the printer (printer settings while the model is being changed): the
 *  printer's own for its model, else the catalog's for that model (before it's connected).
 *  @param {Printer | null | undefined} printer
 *  @param {string | null | undefined} model
 *  @param {{models?: Record<string, {capabilities?: Partial<Capabilities>}>} | null | undefined} catalog
 *  @returns {Capabilities} */
export function modelCaps(printer, model, catalog) {
  if (!model || model === printer?.model) return caps(printer);
  return { ...DEFAULT_CAPS, ...(catalog?.models?.[model]?.capabilities ?? {}) };
}

/** Bed width in mm for previews (LayerView), 256 when the profile doesn't say.
 *  @param {Printer | null | undefined} printer */
export function bedWidth(printer) {
  return caps(printer).bed_size?.[0] ?? 256;
}

/** Status of the live state: {status, busy (printing/paused/preparing), online}.
 *  @param {Partial<PrinterState> | null | undefined} state */
export function statusOf(state) {
  const status = state?.status ?? 'offline';
  return { status, busy: BUSY.includes(status), online: status !== 'offline' };
}

/** What the printer page offers for this printer in this state.
 *  @param {Printer | null | undefined} printer */
export function controls(printer) {
  const c = caps(printer);
  const { busy } = statusOf(printer?.state);
  return {
    jog: !!c.jog, // axes and home
    temps: !!c.temp_control, // tap a temperature to set it
    fans: !!c.fan_control && (busy || c.fan_control === 'always'),
    speeds: Array.from({ length: c.speed_levels || 0 }, (_, i) => i + 1),
    console: !!c.gcode_console, // send G-code
    consoleLog: c.gcode_console === 'log', // … and show the printer's answers
    macros: !!c.macros,
    expert: !!c.gcode_console || !!c.macros, // the "Expert" section with console and macros
    load: !!c.filament_load,
    unloadSlot: c.filament_unload === 'slot',
    unloadCurrent: c.filament_unload === 'current',
    timelapses: !!c.timelapses,
    skip: c.skip_objects != null, // skip objects of a running print
    experimental: c.experimental, // key of the "experimental" note, or null
  };
}

/** Filament slots worth showing: the external spool only when something is on it.
 *  @param {Tool[] | null | undefined} tools
 *  @returns {Tool[]} */
export function usableTools(tools) {
  return (tools ?? []).filter((x) => x.index !== EXTERNAL || !x.empty);
}

/** Name of a slot: its label, "External" for the external spool.
 *  @param {Translate} t
 *  @param {Tool | null | undefined} tl */
export function toolLabel(t, tl) {
  return tl?.label === 'ext' ? t('printers.external') : tl?.label;
}

/** Short label on a slot's swatch. @param {Tool} tl */
export function swatchLabel(tl) {
  return tl.label === 'ext' ? 'E' : tl.label;
}

/** Tooltip of a slot on the card: label · material · not loaded.
 *  @param {Translate} t
 *  @param {Tool} tl */
export function toolTitle(t, tl) {
  const parts = [toolLabel(t, tl)];
  if (tl.empty) parts.push(t('printers.empty_tool'));
  else {
    if (tl.type) parts.push(tl.sub_type ? `${tl.type} ${tl.sub_type}` : tl.type);
    if (tl.loaded === false) parts.push(t('printers.not_loaded'));
  }
  return parts.join(' · ');
}

/** Material of a slot on the printer page.
 *  @param {Translate} t
 *  @param {Tool} tl */
export function toolMaterial(t, tl) {
  return tl.empty ? t('printers.empty_tool') : `${tl.type || '?'}${tl.sub_type ? ` ${tl.sub_type}` : ''}`;
}

/** Second line of a slot on the printer page: vendor · set by hand · profile · loaded · spool left.
 *  @param {Translate} t
 *  @param {Tool} tl */
export function toolDetails(t, tl, left = '') {
  return [
    tl.label === 'ext' ? t('printers.external') : tl.vendor || '',
    tl.manual ? t('slots.manual') : '',
    tl.profile?.name || '',
    tl.loaded === true ? t('detail.loaded') : tl.loaded === false ? t('printers.not_loaded') : '',
    left,
  ]
    .filter(Boolean)
    .join(' · ');
}

/** @typedef {{material: string, archived?: boolean, remaining_weight?: number | null}} Spool  Spoolman spool (parts used here) */

/** Spools to assign to a slot: the matching material first. spools: Spoolman spools.
 *  @template {Spool} S
 *  @param {S[] | null | undefined} spools
 *  @param {Tool | null | undefined} tool
 *  @returns {{match: S[], other: S[]}} */
export function assignChoices(spools, tool) {
  if (!tool) return { match: [], other: [] };
  const free = (spools ?? []).filter((x) => !x.archived && (x.remaining_weight ?? 1) > 0);
  const m = (tool.type || '').toUpperCase();
  return {
    match: free.filter((x) => x.material.toUpperCase() === m),
    other: free.filter((x) => x.material.toUpperCase() !== m),
  };
}

// --- Temperatures -----------------------------------------------------------------------------------------

/** "Nozzle", or "Nozzle 2" when the printer has several.
 *  @param {Translate} t
 *  @param {number} i
 *  @param {number} count */
export function nozzleLabel(t, i, count) {
  return count > 1 ? `${t('printers.nozzle')} ${i + 1}` : t('printers.nozzle');
}

/** A temperature on the card: "215° / 220°" (rounded), "" without a reading.
 *  @param {Temp | null | undefined} x */
export function tempText(x) {
  if (!x || x.cur == null) return '';
  const cur = Math.round(x.cur);
  return x.target ? `${cur}° / ${Math.round(x.target)}°` : `${cur}°`;
}

/** Index of the nozzle in use on a printer with several (toolchanger), or null: one nozzle, or the printer
 *  doesn't say which. On those printers the adapter reports the active extruder as `active_tool`.
 *  @param {Partial<PrinterState> | null | undefined} state
 *  @returns {number | null} */
export function activeNozzle(state) {
  const n = state?.temps?.nozzle?.length ?? 0;
  const a = state?.active_tool;
  return n > 1 && typeof a === 'number' && Number.isInteger(a) && a >= 0 && a < n ? a : null;
}

/** Temperatures on the card: [{key, label, text, tool?, color?}]. A toolchanger shows only the nozzle in use,
 *  with the colour of its spool; without that (one nozzle, active one unknown) a second nozzle only when it's
 *  in use or warm. The printer page's heater list (heaterRows) keeps every nozzle.
 *  @param {Translate} t
 *  @param {Partial<PrinterState> | null | undefined} state */
export function cardTemps(t, state) {
  /** @type {{key: string, label: string, text: string, tool?: number, color?: string | null}[]} */
  const out = [];
  const nozzles = state?.temps?.nozzle ?? [];
  const act = activeNozzle(state);
  nozzles.forEach((n, i) => {
    if (n.cur == null) return;
    if (act != null ? i !== act : !(i === 0 || n.target || n.cur > 40)) return;
    /** @type {{key: string, label: string, text: string, tool?: number, color?: string | null}} */
    const x = { key: `nozzle${i}`, label: nozzleLabel(t, i, nozzles.length), text: tempText(n), tool: i };
    if (act != null) {
      const tl = (state?.tools ?? []).find((y) => y.index === i);
      x.color = tl && !tl.empty ? tl.color || null : null;
    }
    out.push(x);
  });
  if (state?.temps?.bed) out.push({ key: 'bed', label: t('printers.bed'), text: tempText(state.temps.bed) });
  if (state?.temps?.chamber?.cur != null)
    out.push({ key: 'chamber', label: t('printers.chamber'), text: tempText(state.temps.chamber) });
  return out;
}

/** Heaters on the printer page, all of them: [{heater, index, label, value, temp}].
 *  @param {Translate} t
 *  @param {Partial<PrinterState> | null | undefined} state */
export function heaterRows(t, state) {
  const value = (/** @type {Temp} */ x) => `${x.cur}°${x.target ? ` → ${x.target}°` : ''}`;
  const nozzles = state?.temps?.nozzle ?? [];
  const out = nozzles.map((n, i) => ({
    heater: 'nozzle',
    index: i,
    label: nozzleLabel(t, i, nozzles.length),
    value: value(n),
    temp: n,
  }));
  const bed = state?.temps?.bed;
  if (bed) out.push({ heater: 'bed', index: 0, label: t('printers.bed'), value: value(bed), temp: bed });
  return out;
}

/** Quick choices when setting a temperature.
 *  @param {Translate} t
 *  @param {string} heater */
export function tempPresets(t, heater) {
  return heater === 'bed'
    ? [
        { label: t('detail.off'), v: 0 },
        { label: 'PLA', v: 60 },
        { label: 'PETG', v: 75 },
        { label: 'ABS/ASA', v: 100 },
      ]
    : [
        { label: t('detail.off'), v: 0 },
        { label: 'PLA', v: 215 },
        { label: 'PETG', v: 245 },
        { label: 'ABS/ASA', v: 260 },
      ];
}

/** Name of a fan: its text if there is one, else the printer's name for it.
 *  @param {Translate} t
 *  @param {string} n */
export function fanLabel(t, n) {
  const k = `detail.fan_${n}`;
  const v = t(k);
  return v === k ? n.replace(/_/g, ' ') : v;
}

// --- Cameras ----------------------------------------------------------------------------------------------

/** @typedef {{id: string, name: string}} PrinterCamera */

/** Choices of the camera switch: [{value, label}].
 *  @param {Translate} t
 *  @param {PrinterCamera[] | null | undefined} cams */
export function cameraOptions(t, cams) {
  return (cams ?? []).map((c, i) => ({
    value: c.id,
    label: c.name || (c.id === 'main' ? t('detail.cam_main') : t('detail.cam_n', { n: i + 1 })),
  }));
}

/** The camera to show: the chosen one while the printer has it, else the first.
 *  @param {PrinterCamera[] | null | undefined} cams
 *  @param {string} current */
export function pickCamera(cams, current) {
  if (!cams?.length) return current;
  return cams.find((c) => c.id === current) ? current : cams[0].id;
}

// --- State and stage texts --------------------------------------------------------------------------------

/** Print name from the file name: no folder, extension or plate suffix, spaces for underscores.
 *  @param {string | null | undefined} n */
export function prettyName(n) {
  if (!n) return '';
  return n
    .replace(/^.*\//, '')
    .replace(/\.(gcode\.3mf|gcode|3mf)$/i, '')
    .replace(/_\d+$/, '')
    .replace(/[_]+/g, ' ');
}

/** Own text for a Bambu code (print_error, HMS), or null.
 *  @param {Translate} t
 *  @param {string} code */
export function bambuText(t, code) {
  const key = `printers.bambu.${code}`;
  return t(key) === key ? null : t(key);
}

const dash = (/** @type {string} */ c) => `${c.slice(0, 4)}-${c.slice(4)}`;

/** What the printer reports while paused or on an error: Bambu sends codes (print_error, HMS), Klipper text.
 *  @param {Translate} t
 *  @param {Partial<PrinterState> | null | undefined} s */
export function reportText(t, s) {
  if (s?.error) {
    const err = String(s.error);
    if (!err.startsWith('bambu_')) return err;
    const code = err.slice(6);
    return bambuText(t, code) ?? t('printers.reports_code', { code: dash(code) });
  }
  const hms = /^([0-9A-F]{8})_([0-9A-F]{8})/.exec(s?.message || '');
  if (hms) return t('printers.reports_code', { code: `${dash(hms[1])}-${dash(hms[2])}` });
  return s?.message || '';
}

/** Key to load the explanation of the printer's message for (paused or error with a message), '' = none.
 *  @param {Partial<PrinterState> | null | undefined} s
 *  @param {string} lang */
export function reportKey(s, lang) {
  const status = s?.status ?? 'offline';
  return (status === 'paused' || status === 'error') && (s?.error || s?.message)
    ? `${status}|${s?.error ?? ''}|${s?.message ?? ''}|${lang}`
    : '';
}

/** Text of the refill the printer is doing by itself (U1, AMS backup).
 *  @param {Translate} t
 *  @param {Refill | null | undefined} refill */
export function refillText(t, refill) {
  /** @type {Partial<Refill>} */
  const r = refill ?? {};
  if (!r.from) return t('printers.refill.now_unknown');
  if (!r.to || r.to === r.from) return t(r.to ? 'printers.refill.now_same' : 'printers.refill.now_unknown', r);
  return t('printers.refill.now', r);
}

/** Refills done during the running print (once it isn't refilling right now).
 *  @param {Partial<PrinterState> | null | undefined} s
 *  @returns {Refill[]} */
export function refillsDone(s) {
  const { busy } = statusOf(s);
  return busy && s?.stage !== 'refilling' ? (s?.refills ?? []).filter((r) => r.from && r.to) : [];
}

/** @typedef {{text?: string} | null} Report  reportView() of the printer page */

/** Line under the job name: the error, the pause reason, else the stage. report: reportView() or null.
 *  @param {Translate} t
 *  @param {Partial<PrinterState> | null | undefined} s
 *  @param {Report} [report] */
export function stageText(t, s, report = null) {
  const status = s?.status ?? 'offline';
  if (status === 'error') return s?.error ? report?.text || reportText(t, s) : t('printers.status.error');
  const pause = pauseText(t, s, report);
  if (pause) return pause;
  if (s?.stage) {
    const key = `printers.stage.${s.stage}`;
    return t(key) === key ? s.stage : t(key);
  }
  return '';
}

/** Why the print is paused, '' when it isn't.
 *  @param {Translate} t
 *  @param {Partial<PrinterState> | null | undefined} s
 *  @param {Report} [report] */
export function pauseText(t, s, report = null) {
  return s?.status === 'paused' ? report?.text || reportText(t, s) : '';
}

// --- Jobs -------------------------------------------------------------------------------------------------

/** @typedef {{id: number, printer_id: number, status: string, started_at?: string | null, finished_at?: string | null}} Job  a job of store.jobs (parts used here) */

/** Time of the database ("2026-12-18 10:00:00", UTC) or ISO in ms; NaN when missing.
 *  @param {string | null | undefined} v */
export function jobTime(v) {
  return Date.parse((v || '').replace(' ', 'T') + (v?.includes('T') ? '' : 'Z'));
}

/** Ended jobs of the printer, newest first (store.jobs is sorted that way), at most `n`.
 *  @template {Job} J
 *  @param {J[] | null | undefined} jobs
 *  @param {number} printerId */
export function printerHistory(jobs, printerId, n = 10) {
  return (jobs ?? [])
    .filter((j) => j.printer_id === printerId && ['done', 'failed', 'cancelled'].includes(j.status))
    .slice(0, n);
}

/** The last print, if it ran and ended in the last 7 days ("How did it turn out?").
 *  @template {Job} J
 *  @param {J[] | null | undefined} history */
export function rateJob(history, now = Date.now()) {
  const j = history?.[0];
  return j?.started_at && now - jobTime(j.finished_at) < 7 * 864e5 ? j : null;
}

/** The printer's newest job, if it ran and has ended (also cancelled at the printer or in the app).
 *  @template {Job} J
 *  @param {J[] | null | undefined} jobs
 *  @param {number} printerId */
export function lastEndedJob(jobs, printerId) {
  const j = (jobs ?? []).filter((x) => x.printer_id === printerId).sort((a, b) => b.id - a.id)[0];
  return j && ['done', 'cancelled', 'failed'].includes(j.status) && j.started_at ? j : null;
}

/** Offer "Print again": after a finished print, or for a day after a cancel or failure.
 *  @param {string} status
 *  @param {Job | null | undefined} job */
export function showRepeat(status, job, now = Date.now()) {
  return (
    !!job &&
    (status === 'finished' ||
      (['idle', 'error'].includes(status) && job.status !== 'done' && now - jobTime(job.finished_at) < 864e5))
  );
}
