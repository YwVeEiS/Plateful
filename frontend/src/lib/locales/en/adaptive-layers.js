// Adaptive layer height per object (components/AdaptivePanel.svelte, backend/app/engine/adaptive.py).
export default {
  adaptive: {
    title: 'Layer height',
    hint: 'Fine layers on flat slopes and curves, coarse ones on steep walls. Like “Adaptive” and “Smooth” in Orca.',
    apply: 'Adapt layer height',
    quality: 'Quality',
    speed: 'Fast',
    slider: 'Quality or speed',
    chart: 'Layer height over the height of the object',
    axis: 'Layer height',
    summary: 'About {n} layers instead of {m}, {lo} to {hi} mm high.',
    busy: 'Calculating …',
    flat: 'This object is too flat for an adapted layer height.',
    copies: 'The copies of this object have different heights. One adapted layer height cannot fit all of them.',
    ranges: 'Height ranges with their own layer height keep it, the rest around them is adapted.',
    shared:
      'Several objects with a prime tower: all get the same layer height, the finest one at each height. Otherwise the slicer stops.',
    reset: 'Reset',
  },
};
