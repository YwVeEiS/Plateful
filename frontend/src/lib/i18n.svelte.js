// Translations: t('area.key', {placeholder}). If a text is missing in English, the German one applies.
// Only the active language is loaded (one chunk per language, locales/<lang>.js); German as the
// fallback only once a key is missing. main.js waits for the first language before the app starts.
import { reloadOnce } from './lazy.svelte.js';

const loaders = {
  de: () => import('./locales/de.js'),
  en: () => import('./locales/en.js'),
};
export const LANGUAGES = ['de', 'en'];
const FALLBACK = 'de';
const STORE_KEY = 'plateful-lang';

const messages = {}; // language → dictionary, once loaded
const pending = {};

// lang only ever names a loaded language; rev counts loaded languages (t() reads it, so texts follow a late fallback)
export const i18n = $state({ lang: FALLBACK, rev: 0 });

function load(lang) {
  if (messages[lang]) return Promise.resolve(messages[lang]);
  return (pending[lang] ??= loaders[lang]().then(
    (m) => {
      messages[lang] = m.default;
      i18n.rev += 1;
      return m.default;
    },
    (e) => {
      delete pending[lang];
      throw e;
    },
  ));
}

/** 'auto' → language of the device (German, otherwise English). */
export function detect(pref) {
  if (pref === 'de' || pref === 'en') return pref;
  const nav = (navigator.languages?.[0] || navigator.language || 'en').toLowerCase();
  return nav.startsWith('de') ? 'de' : 'en';
}

let wanted = null;

/** Switch the language ('auto', 'de', 'en'); the texts change once its chunk is there. */
export async function setLanguage(pref) {
  const lang = detect(pref);
  wanted = lang;
  try {
    localStorage.setItem(STORE_KEY, lang);
  } catch {
    // private mode: start with the device language next time
  }
  try {
    await load(lang);
  } catch (e) {
    reloadOnce(e); // chunk from an older deploy
    return;
  }
  if (wanted !== lang) return; // a later choice won
  i18n.lang = lang;
  document.documentElement.lang = lang;
}

/** First language at start: the last one used on this device, otherwise the device language. */
export function initLanguage() {
  let last = null;
  try {
    last = localStorage.getItem(STORE_KEY);
  } catch {
    // no storage
  }
  return setLanguage(last || 'auto');
}

function lookup(obj, key) {
  return key.split('.').reduce((o, k) => (o && typeof o === 'object' ? o[k] : undefined), obj);
}

export function t(key, vars) {
  void i18n.rev;
  let s = lookup(messages[i18n.lang], key);
  if (s === undefined && i18n.lang !== FALLBACK) {
    s = lookup(messages[FALLBACK], key);
    if (!messages[FALLBACK]) load(FALLBACK).catch(() => {});
  }
  s ??= key;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => vars[k] ?? m);
  return s;
}

/** Turn an error from api.js into a readable sentence. */
export function errorText(e) {
  const code = e?.code || 'unknown';
  const known =
    lookup(messages[i18n.lang]?.errors, code) !== undefined || lookup(messages[FALLBACK]?.errors, code) !== undefined;
  // e.data: the details of an API error; a stored job error ({code, detail, tool …}) carries them itself
  return known ? t(`errors.${code}`, e?.data || e || {}) : t('errors.unknown', { code });
}

/** Short date in the chosen language. Server times are UTC "YYYY-MM-DD HH:MM:SS". */
export function formatDate(s, { time = false } = {}) {
  if (!s) return '';
  const d = new Date(s.includes('T') ? s : s.replace(' ', 'T') + 'Z');
  return d.toLocaleString(i18n.lang === 'de' ? 'de-DE' : 'en-GB', {
    day: 'numeric',
    month: 'short',
    year: d.getFullYear() === new Date().getFullYear() ? undefined : 'numeric',
    ...(time ? { hour: '2-digit', minute: '2-digit' } : {}),
  });
}
