// Notes after slicing (pre-print check, B3) per account: switched off entirely, or single ones hidden with
// "Don't show again". Kept in the account settings (`precheck`, `precheck_hidden`), so it applies on every device.
// Sticky notes (nozzle too soft, spool may run out) are real problems and always show.
// Pure functions; components/PreCheck.svelte and pages/more/Appearance.svelte apply them via setSetting.

export const HIDDEN_MAX = 200; // as the server keeps them (backend/app/auth.py)
export const LEGACY_KEY = 'plateful-precheck-hidden'; // before: hidden per browser

/** The account's choice: {on, hidden}. Missing settings = on, nothing hidden. */
export function hintPrefs(settings) {
  const s = settings ?? {};
  return {
    on: s.precheck !== false,
    hidden: Array.isArray(s.precheck_hidden) ? s.precheck_hidden.filter((x) => typeof x === 'string') : [],
  };
}

/** The notes to show: sticky ones always; the rest only when notes are on and not hidden. */
export function visibleHints(items, prefs) {
  return (items ?? []).filter((x) => x.sticky || (prefs.on && !prefs.hidden.includes(x.id)));
}

/** How many of these notes are hidden by "Don't show again" (only counted while notes are on). */
export function hiddenCount(items, prefs) {
  if (!prefs.on) return 0;
  return (items ?? []).filter((x) => !x.sticky && prefs.hidden.includes(x.id)).length;
}

/** List with `id` hidden (newest last, capped). */
export function withHidden(hidden, id) {
  return [...hidden.filter((x) => x !== id), id].slice(-HIDDEN_MAX);
}

/** List without the given ids (show these again). */
export function withoutHidden(hidden, ids) {
  const drop = new Set(ids);
  return hidden.filter((x) => !drop.has(x));
}

/** Merge notes hidden in this browser before (old key) into the account's list; null if there is nothing to add. */
export function mergeLegacy(hidden, legacyJson) {
  let old;
  try {
    old = JSON.parse(legacyJson || '[]');
  } catch {
    return null;
  }
  if (!Array.isArray(old)) return null;
  const add = old.filter((x) => typeof x === 'string' && x && !hidden.includes(x));
  return add.length ? [...hidden, ...add].slice(-HIDDEN_MAX) : null;
}
