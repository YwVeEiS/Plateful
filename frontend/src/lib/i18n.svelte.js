// Übersetzungen: t('bereich.schluessel', {platzhalter}). Fehlt ein Text im Englischen, gilt der deutsche.
import de from './locales/de.js';
import en from './locales/en.js';

const messages = { de, en };
export const LANGUAGES = ['de', 'en'];

export const i18n = $state({ lang: detect('auto') });

/** 'auto' → Sprache des Geräts (Deutsch, sonst Englisch). */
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

/** Fehler aus api.js in einen lesbaren Satz übersetzen. */
export function errorText(e) {
  const code = e?.code || 'unknown';
  const known = lookup(messages.de.errors, code) !== undefined;
  return known ? t(`errors.${code}`, e?.data || {}) : t('errors.unknown', { code });
}

/** Datum kurz und in der eingestellten Sprache. Server-Zeiten sind UTC „YYYY-MM-DD HH:MM:SS“. */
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
