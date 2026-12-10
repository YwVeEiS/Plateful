// Translations: t('area.key', {placeholder}). If a text is missing in English, the German one applies.
import de from './locales/de.js';
import en from './locales/en.js';
import { mergeAreas } from './locales/merge.js';

// plus the texts per area in locales/de/*.js and locales/en/*.js (see merge.js)
const messages = {
  de: mergeAreas(de, import.meta.glob('./locales/de/*.js', { eager: true, import: 'default' })),
  en: mergeAreas(en, import.meta.glob('./locales/en/*.js', { eager: true, import: 'default' })),
};
export const LANGUAGES = ['de', 'en'];

export const i18n = $state({ lang: detect('auto') });

/** 'auto' → language of the device (German, otherwise English). */
export function detect(pref) {
  if (pref === 'de' || pref === 'en') return pref;
  const nav = (navigator.languages?.[0] || navigator.language || 'en').toLowerCase();
  return nav.startsWith('de') ? 'de' : 'en';
}

export function setLanguage(pref) {
  i18n.lang = detect(pref);
  document.documentElement.lang = i18n.lang;
}

function lookup(obj, key) {
  return key.split('.').reduce((o, k) => (o && typeof o === 'object' ? o[k] : undefined), obj);
}

export function t(key, vars) {
  let s = lookup(messages[i18n.lang], key) ?? lookup(messages.de, key) ?? key;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (vars[k] ?? m));
  return s;
}

/** Turn an error from api.js into a readable sentence. */
export function errorText(e) {
  const code = e?.code || 'unknown';
  const known = lookup(messages.de.errors, code) !== undefined;
  return known ? t(`errors.${code}`, e?.data || {}) : t('errors.unknown', { code });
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
