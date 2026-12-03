// Drucker, Aufträge und Slice-Ergebnisse: einmal laden, danach hält der Live-Kanal alles aktuell.
import { get } from './api.js';
import { onLive } from './live.svelte.js';

export const store = $state({
  loaded: false,
  error: null,
  catalog: null,
  printers: [],
  jobs: [],
  slices: {}, // id → slice (nur die, die diese Sitzung angestoßen hat)
});

let started = false;

export async function loadPrinters() {
  try {
    const [cat, p, j] = await Promise.all([
      store.catalog ? Promise.resolve(store.catalog) : get('/catalog'),
      get('/printers'),
      get('/jobs'),
    ]);
    store.catalog = cat;
    store.printers = p.printers;
    store.jobs = j.jobs;
    store.error = null;
  } catch (e) {
    store.error = e;
  } finally {
    store.loaded = true;
  }
}

export function startPrinters() {
  if (started) return;
  started = true;
  onLive((msg) => {
    if (msg.type === 'hello' && store.loaded) loadPrinters(); // nach Neuverbindung frisch holen
    else if (msg.type === 'printer') upsertPrinter(msg.printer);
    else if (msg.type === 'printer_removed') store.printers = store.printers.filter((p) => p.id !== msg.id);
    else if (msg.type === 'job') upsertJob(msg.job);
    else if (msg.type === 'slice' && store.slices[msg.slice.id]) store.slices[msg.slice.id] = msg.slice;
  });
  loadPrinters();
}

export function upsertPrinter(p) {
  const i = store.printers.findIndex((x) => x.id === p.id);
  if (i >= 0) store.printers[i] = p;
  else store.printers.push(p);
}

export function upsertJob(j) {
  const i = store.jobs.findIndex((x) => x.id === j.id);
  if (i >= 0) store.jobs[i] = j;
  else store.jobs.unshift(j);
}

export function printerById(id) {
  return store.printers.find((p) => p.id === id);
}

export function modelLabel(model) {
  return store.catalog?.models?.[model]?.label ?? String(model ?? '').replace(/^orca:/, '');
}

/** Catalog again (after a printer was added or got another model, or a printer profile was imported). */
export async function refreshCatalog() {
  try {
    store.catalog = await get('/catalog');
  } catch {
    /* keep the old one */
  }
  machines = null;
}

// every printer model the slicer knows, for the model picker (loaded on first use)
let machines = null;
export function loadMachines() {
  if (!machines) machines = get('/catalog/machines').then((r) => r.machines).catch((e) => { machines = null; throw e; });
  return machines;
}

/** Wurden die Einstellungen einer 3MF (printer_model aus der Datei) für dieses Druckermodell gemacht?
 *  Gleiche Regel wie catalog.same_printer im Backend; unbekannt zählt als gleich. */
export function samePrinter(model, creator) {
  const m = store.catalog?.models?.[model];
  if (!creator || !m) return true;
  const norm = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
  const c = norm(creator);
  return [m.label, m.machine].some((n) => norm(n) && (c.startsWith(norm(n)) || norm(n).startsWith(c)));
}

/** Wartende Aufträge eines Druckers (Warteschlange), älteste zuerst. */
export function queueOf(printerId) {
  return store.jobs
    .filter((j) => j.printer_id === printerId && ['queued', 'uploaded', 'sending'].includes(j.status))
    .sort((a, b) => a.position - b.position || a.id - b.id);
}

/** Zuletzt fehlgeschlagene Aufträge (zum erneuten Starten). */
export function failedOf(printerId) {
  return store.jobs.filter((j) => j.printer_id === printerId && j.status === 'failed').slice(0, 3);
}

// --- Formatierung -------------------------------------------------------------------

export function duration(sec) {
  if (sec == null || !isFinite(sec)) return '';
  const m = Math.max(1, Math.round(sec / 60));
  const h = Math.floor(m / 60);
  const r = m % 60;
  if (!h) return `${m} min`;
  return r ? `${h} h ${r} min` : `${h} h`;
}

export function grams(g) {
  if (g == null) return '';
  return g < 10 ? `${g.toFixed(1).replace('.', ',')} g` : `${Math.round(g)} g`;
}

/** Ende als Uhrzeit („fertig um 14:35“). */
export function endClock(sec, lang) {
  if (!sec) return '';
  const d = new Date(Date.now() + sec * 1000);
  const time = d.toLocaleTimeString(lang === 'de' ? 'de-DE' : 'en-GB', { hour: '2-digit', minute: '2-digit' });
  const days = Math.round((new Date(d).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 864e5);
  return { time, days };
}

// --- Farben -------------------------------------------------------------------------

function rgb(hex) {
  const h = (hex || '').replace('#', '');
  if (h.length < 6) return null;
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
}

/** Abstand zweier Farben (grob wahrnehmungsgerecht, „redmean“). */
export function colorDistance(a, b) {
  const x = rgb(a);
  const y = rgb(b);
  if (!x || !y) return 1e9;
  const r = (x[0] + y[0]) / 2;
  const d = x.map((v, i) => v - y[i]);
  return Math.sqrt((2 + r / 256) * d[0] ** 2 + 4 * d[1] ** 2 + (2 + (255 - r) / 256) * d[2] ** 2);
}

/** Werkzeuge, in denen etwas steckt (für die Zuordnung). */
export function usableTools(printer) {
  return (printer?.state?.tools ?? []).filter((t) => !t.empty && (t.type || t.color));
}

/** Filamente des Modells automatisch Werkzeugen zuordnen: gleiches Material, ähnlichste Farbe. */
export function autoMapping(filaments, printer, multi = filaments.length > 1) {
  let tools = usableTools(printer);
  // Mehrfarbig: die externe Spule (Bambu 254) lässt sich nicht mit dem AMS mischen
  const ams = tools.filter((t) => t.index !== 254);
  if (multi && ams.length) tools = ams;
  if (!tools.length) return filaments.map(() => 0);
  return filaments.map((f) => {
    let best = tools[0];
    let score = Infinity;
    for (const t of tools) {
      const same = !f.type || !t.type || normType(t.type) === normType(f.type);
      // nicht eingezogene Spulen (U1: Filament nicht im Werkzeug) nur, wenn nichts anderes passt
      const s = colorDistance(f.color, t.color) + (same ? 0 : 2000) + (t.loaded === false ? 1000 : 0);
      if (s < score) {
        score = s;
        best = t;
      }
    }
    return best.index;
  });
}

function normType(s) {
  const t = String(s).toUpperCase().split(/[\s-]/)[0];
  return t === 'PET' ? 'PETG' : t;
}

/** Schrift auf einer Farbfläche: hell oder dunkel. */
export function onColor(hex) {
  const c = rgb(hex);
  if (!c) return 'var(--text)';
  return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2] > 150 ? '#1d1d1f' : '#fff';
}
