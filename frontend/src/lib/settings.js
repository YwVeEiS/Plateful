// Account settings (session.user.settings): keys, defaults, choices and limits in one place. Mirrors the
// schema of the server (backend/app/settings_schema.py, UserSettings). settings.test.js checks this file against
// settings.schema.json, which the server's tests check against the schema, so the two can't drift apart.
// Read with setting()/settingOf(), write with setSetting() (lib/session.svelte.js): an unknown key throws.

export const SETTING_DEFAULTS = Object.freeze({
  language: 'auto',
  theme: 'auto',
  accent: '', // empty = the installation's accent colour
  advanced: false, // advanced switch in the print flow
  precheck: true, // notes of the pre-print check after slicing (lib/hints.js)
  precheck_hidden: Object.freeze([]), // notes hidden with "Don't show again", newest last
  expert: false, // experienced mode: hides the help for beginners (lib/hints.js isExpert)
  first_layer: false, // look at the first layer of own prints
});

export const SETTING_KEYS = Object.freeze(Object.keys(SETTING_DEFAULTS));

export const LANGUAGES = Object.freeze(['auto', 'de', 'en']);
export const THEMES = Object.freeze(['auto', 'light', 'dark']);
export const ACCENTS = Object.freeze([
  'blue',
  'indigo',
  'purple',
  'pink',
  'red',
  'orange',
  'yellow',
  'green',
  'teal',
  'graphite',
]);
// allowed values of the settings that are a choice ('' for accent = the installation's colour)
export const SETTING_CHOICES = Object.freeze({ language: LANGUAGES, theme: THEMES, accent: ['', ...ACCENTS] });

export const PRECHECK_HIDDEN_MAX = 200; // the server keeps the newest ones
export const PRECHECK_ID_MAX = 120; // longer ids are refused

/** Throws for a key that isn't an account setting (a typo shows right away, not as a silently lost value). */
export function checkKey(key) {
  if (!Object.hasOwn(SETTING_DEFAULTS, key)) throw new Error(`unknown account setting: ${key}`);
  return key;
}

/** One setting from a settings object (missing = the default). */
export function settingOf(settings, key) {
  checkKey(key);
  return settings?.[key] ?? SETTING_DEFAULTS[key];
}
