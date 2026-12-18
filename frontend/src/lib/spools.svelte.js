// Spools from Spoolman (through the backend). Loads when needed and fresh when the server reports "spools".
import { get } from './api.js';
import { onLive } from './live.svelte.js';

export const spoolStore = $state({
  loaded: false,
  loading: false,
  configured: false,
  reachable: true,
  error: null,
  spools: [],
  currency: 'EUR',
  spoolman_url: '',
  price_per_kg: null,
});

let wanted = false;

export async function loadSpools() {
  wanted = true;
  if (spoolStore.loading) return;
  spoolStore.loading = true;
  try {
    const r = await get('/spools');
    Object.assign(spoolStore, {
      configured: r.configured,
      reachable: r.reachable !== false,
      error: r.error || null,
      spools: r.spools || [],
      currency: r.currency || 'EUR',
      spoolman_url: r.spoolman_url || '',
      price_per_kg: r.price_per_kg ?? null,
      loaded: true,
    });
  } catch (e) {
    spoolStore.error = e;
  } finally {
    spoolStore.loading = false;
  }
}

onLive((msg) => {
  if (wanted && (msg.type === 'spools' || msg.type === 'hello')) loadSpools();
});

export function spoolById(id) {
  return id ? spoolStore.spools.find((s) => s.id === Number(id)) : null;
}

export function grams(g) {
  if (g == null) return '';
  return g >= 1000 ? `${(g / 1000).toFixed(2).replace('.', ',')} kg` : `${Math.round(g)} g`;
}

export function money(v, currency = spoolStore.currency) {
  if (v == null) return '';
  try {
    return new Intl.NumberFormat(undefined, { style: 'currency', currency: currency || 'EUR' }).format(v);
  } catch {
    return `${v.toFixed(2)} ${currency}`;
  }
}

export function spoolTitle(s) {
  if (!s) return '';
  return [s.vendor, s.name || s.material].filter(Boolean).join(' ');
}
