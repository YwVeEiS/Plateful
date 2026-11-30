// Sitzung, Konto und Einstellungen (Sprache, Erscheinungsbild, Akzentfarbe).
import { get, post, put, setUnauthorizedHandler } from './api.js';
import { setLanguage } from './i18n.svelte.js';

export const ACCENTS = ['blue', 'indigo', 'purple', 'pink', 'red', 'orange', 'yellow', 'green', 'teal', 'graphite'];

export const session = $state({
  loaded: false,
  user: null,
  setupNeeded: false,
  serverVersion: null,
  local: false, // lokaler Modus der App (Backend auf diesem Gerät)
  app: { instance_name: 'Plateful', default_language: 'auto', accent: 'blue' },
  error: null,
});

// Version dieser App (beim Build gesetzt)
export const appVersion = import.meta.env.VITE_APP_VERSION || 'dev';

export async function loadSession() {
  try {
    const s = await get('/auth/state', { quiet401: true });
    session.user = s.user;
    session.setupNeeded = s.setup_needed;
    session.serverVersion = s.version ?? null;
    session.local = !!s.local;
    session.app = s.app;
    session.error = null;
  } catch (e) {
    session.user = null;
    session.error = e;
  }
  session.loaded = true;
  applyLook();
}

export function setUser(user) {
  session.user = user;
  session.setupNeeded = false;
  applyLook();
}

setUnauthorizedHandler(() => {
  session.user = null;
});

export async function logout() {
  try {
    await post('/auth/logout');
  } catch {
    /* trotzdem lokal abmelden */
  }
  session.user = null;
  location.hash = '#/';
}

let saveTimer;
/** Einstellung sofort übernehmen, verzögert speichern. */
export function setSetting(key, value) {
  if (!session.user) return;
  session.user.settings = { ...session.user.settings, [key]: value };
  applyLook();
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => put('/me/settings', { settings: session.user.settings }).catch(() => {}), 400);
}

/** Sprache, Hell/Dunkel und Akzentfarbe auf die Seite anwenden. */
export function applyLook(preview) {
  const s = { ...(session.user?.settings ?? {}), ...(preview ?? {}) };
  const root = document.documentElement;
  const theme = s.theme ?? 'auto';
  if (theme === 'auto') root.removeAttribute('data-theme');
  else root.setAttribute('data-theme', theme);
  const accent = s.accent || session.app?.accent || 'blue';
  root.setAttribute('data-accent', accent);
  setLanguage(s.language && s.language !== 'auto' ? s.language : session.app?.default_language || 'auto');
  // Statusleiste/Browser-Chrome passend färben
  const dark =
    theme === 'dark' || (theme === 'auto' && window.matchMedia('(prefers-color-scheme: dark)').matches);
  for (const m of document.querySelectorAll('meta[name="theme-color"]')) m.content = dark ? '#000000' : '#f5f5f7';
}

window.matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change', () => applyLook());
