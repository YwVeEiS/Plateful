// Notes after slicing (pre-print check, B3) per account: switched off entirely, or single ones hidden with
// "Don't show again". Kept in the account settings (`precheck`, `precheck_hidden`), so it applies on every device.
// Sticky notes (nozzle too soft, spool may run out) are real problems and always show.
// Pure functions; components/PreCheck.svelte and pages/more/Hints.svelte apply them via setSetting.

export const HIDDEN_MAX = 200; // as the server keeps them (backend/app/auth.py)
export const LEGACY_KEY = 'plateful-precheck-hidden'; // before: hidden per browser

/** Experienced mode (account setting `expert`, off by default): hides the help for beginners — explanations
 *  (ⓘ), purpose chips, learning card, material guide row, learning projects and the tips of the pre-print check.
 *  Real errors and warnings (sticky notes, slicer warnings, printer errors) always show. */
export function isExpert(settings) {
  return settings?.expert === true;
}

/** The account's choice: {on, hidden, expert}. Missing settings = on, nothing hidden, not experienced. */
export function hintPrefs(settings) {
  const s = settings ?? {};
  return {
    on: s.precheck !== false,
    expert: isExpert(s),
    hidden: Array.isArray(s.precheck_hidden) ? s.precheck_hidden.filter((x) => typeof x === 'string') : [],
  };
}

/** Can this note show at all with these prefs (before "Don't show again")? In experienced mode only warnings. */
function allowed(x, prefs) {
  return prefs.on && (!prefs.expert || !!x.warn);
}

/** The notes to show: sticky ones always; the rest only when allowed and not hidden. */
export function visibleHints(items, prefs) {
  return (items ?? []).filter((x) => x.sticky || (allowed(x, prefs) && !prefs.hidden.includes(x.id)));
}

/** How many of these notes are hidden by "Don't show again" (only those that could show otherwise). */
export function hiddenCount(items, prefs) {
  return (items ?? []).filter((x) => !x.sticky && allowed(x, prefs) && prefs.hidden.includes(x.id)).length;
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
