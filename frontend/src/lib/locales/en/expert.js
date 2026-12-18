// Experienced mode (lib/hints.js isExpert, switch on pages/more/Hints.svelte).
export default {
  expert: {
    header: 'Experienced mode',
    on: 'Hide help for beginners',
    footer:
      'Hides explanations (ⓘ), purpose presets, the "First steps" card, the material guide in the slot, learning projects and the tips after slicing. Errors and warnings still show. "First steps" and "Materials" stay under More. Applies to your account on all devices.',
    precheck_footer:
      "In experienced mode the tips are hidden. Only slicer warnings and real problems like a nozzle that is too soft or a spool that won't last show.",
  },
};
