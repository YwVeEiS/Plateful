// Session, account and settings (language, appearance, accent colour).
import { get, post, put, setUnauthorizedHandler } from './api.js';
import { setLanguage } from './i18n.svelte.js';
import { checkKey, settingOf } from './settings.js';

export const session = $state({
  loaded: false,
  user: null,
  setupNeeded: false,
  serverVersion: null,
  local: false, // the app's local mode (backend on this device)
  app: { instance_name: 'Plateful', default_language: 'auto', accent: 'blue' },
  error: null,
});

// version of this app (set at build time)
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

/** One account setting of the signed-in user (keys and defaults: lib/settings.js). */
export function setting(key) {
  return settingOf(session.user?.settings, key);
}

let saveTimer;
let pending = {};
/** Apply an account setting right away, save it delayed. Only the changed keys go to the server. */
export function setSetting(key, value) {
  checkKey(key);
  if (!session.user) return;
  session.user.settings = { ...session.user.settings, [key]: value };
  pending[key] = value;
  applyLook();
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    const settings = pending;
    pending = {};
    put('/me/settings', { settings }).catch(() => {});
  }, 400);
}

/** Apply language, light/dark and accent colour to the page. */
export function applyLook(preview) {
  const s = { ...(session.user?.settings ?? {}), ...(preview ?? {}) };
  const root = document.documentElement;
  const theme = settingOf(s, 'theme');
  if (theme === 'auto') root.removeAttribute('data-theme');
  else root.setAttribute('data-theme', theme);
  // index.html colours the start splash with it before the first paint (only signed in: the choice belongs to the account)
  if (session.user && !preview) {
    try {
      localStorage.setItem('plateful-theme', theme);
    } catch {
      // no storage: the splash follows the system
    }
  }
  const accent = settingOf(s, 'accent') || session.app?.accent || 'blue';
  root.setAttribute('data-accent', accent);
  const language = settingOf(s, 'language');
  setLanguage(language !== 'auto' ? language : session.app?.default_language || 'auto');
  // colour the status bar/browser chrome to match
  const dark = theme === 'dark' || (theme === 'auto' && window.matchMedia('(prefers-color-scheme: dark)').matches);
  for (const m of document.querySelectorAll('meta[name="theme-color"]')) m.content = dark ? '#000000' : '#f5f5f7';
}

window.matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change', () => applyLook());
