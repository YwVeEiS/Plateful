// More colours than slots: swap the spool during the print (lib/swaps.js, components/printsetup/SwapSection.svelte,
// components/SwapCard.svelte).
export default {
  swap: {
    title: 'More colours than slots',
    switch: 'Swap during the print',
    switch_sub: 'Colours that come one after another share a slot.',
    foot_live:
      'When the old colour is done, Plateful tells you. Swap the spool in time and tap “Swapped”, and the print goes on without stopping. Otherwise it waits at the pause.',
    foot_pause:
      'The printer pauses before the swap. Plateful tells you beforehand. Swap the filament on the printer’s screen (unload, load the new one), then it goes on.',
    after_slice: 'After slicing, Plateful shows here when the swaps happen.',
    summary: '{colors} colours, {slots} slots: {n} swap(s) during the print',
    conflicts: 'This won’t work: colours overlap on the same slot {n}×',
    slot: 'Slot {slot}',
    tool: 'Tool {slot}',
    at_layer: 'from layer {layer}',
    no_stop: 'possible without stopping',
    with_pause: 'with a pause',
    load_first: '{slot}: load this colour before the start',
    conflict_layers: '{slot}: both on layers {from}–{to}',
    conflict_order: '{slot}: both on the same layer',
    conflict_material: '{slot}: different materials, only the same material can be swapped',
    suggestion: 'Plateful found a mapping without overlaps.',
    apply: 'Apply',
    card_title: 'Swap the spool',
    now_live: 'Swap {slot} for this colour now',
    coming: 'The printer pauses at layer {layer}: swap {slot} for this colour',
    waiting: 'Paused: swap {slot} for this colour',
    waiting_unload: 'Paused: unload on the printer’s screen, swap {slot} for this colour and load it',
    done_btn: 'Swapped',
    done_toast: 'Thanks, it goes on.',
    done_toast_later: 'Thanks. It goes on right away at the pause.',
  },
  notify: {
    kind_swap: 'Swap the spool',
  },
  errors: {
    swap_conflict: 'Colours on the same slot overlap. Map them differently or switch swapping off.',
    swap_start:
      'A slot needs another colour before the start (see “More colours than slots”). Load it, check the slot’s colour, then start.',
    swap_failed: 'The pauses for the spool swap couldn’t be added.',
    swap_in_pause: 'This tool can only be swapped in the pause.',
    swap_not_due: 'The old colour is still needed. Wait until Plateful tells you.',
    swap_not_found: 'This swap doesn’t exist.',
    job_not_running: 'The print isn’t running any more.',
  },
};
