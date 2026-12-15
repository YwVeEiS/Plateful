// Colours of the layer preview (components/LayerView.svelte): by feature or by filament.
// filaments: per filament (= tool T0, T1 … in the G-code) { color, type, slot } of the slot it was mapped to.
// The G-code itself only knows the colours of the file (Orca's default for an STL), not what is loaded.

export const hex = (c) => (typeof c === 'string' && /^#?[0-9a-f]{6}/i.test(c) ? '#' + c.replace('#', '').slice(0, 6) : null);

const FALLBACK = '#c9ccd1';

// colour per tool: the mapped spool, else the colour from the G-code
export function toolColors(filaments = [], gcodeColors = []) {
  const n = Math.max(filaments.length, gcodeColors.length, 1);
  return Array.from({ length: n }, (_, i) => hex(filaments[i]?.color) || hex(gcodeColors[i]) || FALLBACK);
}

// tools that occur in the segments, sorted
export function usedTools(tools) {
  const seen = new Uint8Array(256);
  for (let i = 0; i < tools.length; i++) seen[tools[i]] = 1;
  const out = [];
  for (let t = 0; t < 256; t++) if (seen[t]) out.push(t);
  return out;
}

// legend for the filament view: one entry per tool used
export function filamentLegend(filaments = [], gcodeColors = [], used = []) {
  const cols = toolColors(filaments, gcodeColors);
  return used.map((tool) => ({
    tool,
    color: cols[tool] ?? FALLBACK,
    type: filaments[tool]?.type || null,
    slot: filaments[tool]?.slot || null,
  }));
}

// remembered choice, separately for single- and multi-colour prints;
// without one: filament colours for multi-colour prints, features for single-colour ones
export const MODE_KEY = 'plateful-layer-colors';

export function pickMode(stored, multi) {
  const v = stored?.[multi ? 'multi' : 'single'];
  return v === 'type' || v === 'tool' ? v : multi ? 'tool' : 'type';
}

export function rememberMode(stored, multi, mode) {
  return { ...(stored && typeof stored === 'object' ? stored : {}), [multi ? 'multi' : 'single']: mode };
}

export function loadModes(storage = globalThis.localStorage) {
  try {
    const v = JSON.parse(storage?.getItem(MODE_KEY) || 'null');
    return v && typeof v === 'object' ? v : null;
  } catch {
    return null;
  }
}

export function saveModes(modes, storage = globalThis.localStorage) {
  try {
    storage?.setItem(MODE_KEY, JSON.stringify(modes));
  } catch {
    // private mode / full: just don't remember
  }
}
