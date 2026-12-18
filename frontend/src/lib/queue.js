// Queue across printers (feature 8): helpers without state (tested in queue.test.js).

export const OPEN = ['waiting', 'slicing', 'ready', 'sending', 'printing'];

/** Open orders in their order (position), the ended ones after them, newest first. */
export function sortedOrders(list) {
  const open = list.filter((o) => OPEN.includes(o.status)).sort((a, b) => a.position - b.position || a.id - b.id);
  const ended = list.filter((o) => !OPEN.includes(o.status)).sort((a, b) => b.id - a.id);
  return { open, ended };
}

/** For the printers page: waiting orders and those ready to start. */
export function orderCounts(list) {
  return {
    waiting: list.filter((o) => o.status === 'waiting' || o.status === 'slicing').length,
    ready: list.filter((o) => o.status === 'ready').length,
  };
}

/** Wished filaments from the printer of the preview: material and colour of the mapped tool, else the file's. */
export function wantsFrom(filaments, mapping, tools) {
  return filaments.map((f, i) => {
    const tl = tools.find((x) => x.index === mapping[i]);
    return { type: tl?.type || f?.type || null, color: tl?.color || f?.color || null };
  });
}

// --- Colour matching, same rules as backend/app/printers/matching.py (for the "fits right now" hint) ---

export const SIMILAR = 130;
export const EXACT = 15;

function rgb(hex) {
  const h = String(hex || '').replace('#', '');
  if (h.length < 6) return null;
  const v = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
  return v.some(Number.isNaN) ? null : v;
}

/** "redmean" distance of two colours, like colorDistance in printers.svelte.js. */
export function distance(a, b) {
  const x = rgb(a);
  const y = rgb(b);
  if (!x || !y) return 1e9;
  const r = (x[0] + y[0]) / 2;
  const d = x.map((v, i) => v - y[i]);
  return Math.sqrt((2 + r / 256) * d[0] ** 2 + 4 * d[1] ** 2 + (2 + (255 - r) / 256) * d[2] ** 2);
}

export function normType(t) {
  const s = String(t || '')
    .toUpperCase()
    .trim()
    .split(/[\s-]/)[0];
  return s === 'PET' ? 'PETG' : s;
}

function toolFits(want, tool, mode) {
  const w = normType(want.type);
  const t = normType(tool.type);
  if (!t && !tool.color) return mode === 'any';
  if (w && t && w !== t) return false;
  if (w && !t && mode !== 'any') return false;
  if (mode === 'any' || !want.color) return true;
  return distance(want.color, tool.color) <= (mode === 'exact' ? EXACT : SIMILAR);
}

/** Does a printer have every wished filament loaded? (bed size and nozzle are checked by the server) */
export function printerFits(wants, printer, mode) {
  const all = printer?.state?.tools ?? [];
  let tools = all.filter((t) => !t.empty && t.loaded !== false);
  if (wants.length > 1 && tools.some((t) => t.index !== 254)) tools = tools.filter((t) => t.index !== 254);
  if (!tools.length) return mode === 'any' && !all.length;
  return wants.every((w) => tools.some((t) => toolFits(w, t, mode)));
}
