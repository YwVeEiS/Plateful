// Adaptive layer height of an object (components/AdaptivePanel.svelte). The server computes the profile
// (backend/app/engine/adaptive.py, POST /slices/adaptive); here only what the panel shows of it.
// A profile is Orca's list z0, h0, z1, h1, … (layer height h at height z, linear in between).

export const QUALITY = 0.5; // 0 = finest, 1 = fastest, like Orca's slider

/** Layer height of a profile at z. */
export function heightAt(profile, z) {
  for (let i = 0; i + 3 < profile.length; i += 2) {
    const [z0, h0, z1, h1] = profile.slice(i, i + 4);
    if (z <= z1 + 1e-6) return z1 - z0 < 1e-6 ? h0 : h0 + ((h1 - h0) * Math.max(0, z - z0)) / (z1 - z0);
  }
  return profile[profile.length - 1];
}

/** Number of layers of an object with this profile (as Orca stacks them: each layer as high as the profile says
 * at its bottom). */
export function layerCount(profile, height) {
  if (!profile?.length || !(height > 0)) return 0;
  let z = 0;
  let n = 0;
  while (z < height - 1e-4 && n < 100000) {
    z += Math.max(0.01, heightAt(profile, z));
    n++;
  }
  return n;
}

/** Layers with the same height everywhere: the first one, then the normal height. */
export function uniformCount(height, first, layer) {
  if (!(height > 0)) return 0;
  return height <= first ? 1 : 1 + Math.ceil((height - first) / layer - 1e-6);
}

/** Smallest and largest layer height of a profile, first layer left out. */
export function span(profile) {
  const hs = profile.filter((_, i) => i % 2 === 1).slice(1);
  return hs.length ? [Math.min(...hs), Math.max(...hs)] : [0, 0];
}

/** SVG paths of the chart: z upwards (0 at the bottom), layer height to the right (lim.min left, lim.max right).
 * Returns {line, area} for a w × h box. */
export function chartPaths(profile, height, lim, w, h) {
  if (!profile?.length || !(height > 0)) return { line: '', area: '' };
  const lo = lim.min;
  const range = Math.max(1e-6, lim.max - lo);
  const x = (v) => (((Math.min(Math.max(v, lo), lim.max) - lo) / range) * w).toFixed(1);
  const y = (z) => (h - (Math.min(z, height) / height) * h).toFixed(1);
  const pts = [];
  for (let i = 2; i + 1 < profile.length; i += 2) pts.push(`${x(profile[i + 1])},${y(profile[i])}`);
  if (!pts.length) return { line: '', area: '' };
  const line = `M${pts.join('L')}`;
  const top = y(profile[profile.length - 2]);
  const bottom = y(profile[2]);
  return { line, area: `${line}L0,${top}L0,${bottom}Z` };
}

/** Has any height range of the object its own layer height? (It keeps it, the profile goes around it.) */
export const rangesWithHeight = (ranges) => (ranges ?? []).some((r) => r.settings?.layer_height);
