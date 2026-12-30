// More colours than slots (backend engine/swaps.py, swapwatch.py): colours whose layers don't overlap share one
// slot, the spool is swapped during the print. The plan comes from GET /api/slices/{id}/swaps; the running job
// keeps its swaps in options.swaps with a state (pending → due/waiting → confirmed → done).

/** Filaments that come into a slot during the print (they keep their own colour in the preview). */
export function swapIns(plan) {
  return new Set((plan?.swaps ?? []).flatMap((s) => s.to ?? []));
}

/** Colour shown for filament i: its own one if it is swapped in, else the spool's, else the file's. */
export function colorFor(i, { plan, own, spool }) {
  if (swapIns(plan).has(i)) return own || spool || null;
  return spool || own || null;
}

/** Before slicing: do different colours share a slot? (then the plan comes after slicing)
 *  same(a, b): two colours count as the same spool (colorDistance ≤ the matching limit). */
export function sharesSlot(mapping = [], colors = [], shown = [], same = (a, b) => a === b) {
  const bySlot = new Map();
  for (const i of shown) {
    const m = mapping[i];
    if (m == null || m < 0) continue;
    const list = bySlot.get(m) ?? [];
    if (list.some((c) => !same(c, colors[i]))) return true;
    list.push(colors[i]);
    bySlot.set(m, list);
  }
  return false;
}

/** What the hint says, or null when there's nothing to say: {colors, slots, swaps, live, conflicts}. */
export function summary(plan) {
  if (!plan?.known || (!plan.swaps?.length && !plan.conflicts?.length)) return null;
  return {
    colors: plan.colors,
    slots: plan.slots,
    swaps: plan.swaps.length,
    live: plan.swaps.filter((s) => s.live).length,
    conflicts: plan.conflicts.length,
  };
}

/** Slots that need another spool before the start (the first colour of the slot isn't loaded). */
export function startChanges(plan) {
  return (plan?.start ?? []).filter((s) => !s.ok);
}

/** Apply a suggested mapping: unused filaments (-1 in the suggestion) keep their slot. */
export function applySuggestion(mapping = [], suggestion = []) {
  return mapping.map((m, i) => (suggestion[i] != null && suggestion[i] >= 0 ? suggestion[i] : m));
}

/** Swaps of a running job the user has to act on: due (swap now / pause coming) or waiting (paused). */
export function openSwaps(job) {
  return (job?.options?.swaps ?? []).filter((s) => s.state === 'due' || s.state === 'waiting');
}

/** A job whose swaps changed (live message "swaps"): the same job with the new list. */
export function withSwaps(job, swaps) {
  return { ...job, options: { ...(job.options ?? {}), swaps } };
}

/** Can "Swapped" be tapped now? Live swaps when due, every swap while the printer waits in its pause. */
export function canConfirm(s) {
  return s.state === 'waiting' || (s.state === 'due' && !!s.live);
}
