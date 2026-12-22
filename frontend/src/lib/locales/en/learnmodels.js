// Learning models (B9): group "For learning" in the test model picker, "what to watch for" and a hint after the
// print. Key per model = id from backend/app/samples.py (learn=True).
export default {
  learnmodels: {
    group: 'For learning',
    group_text: 'Each model shows one thing. After the print Plateful tells you what to look at.',
    more: 'More test models',
    watch_label: 'Watch for:',
    check_label: 'Learning model {name}:',
    watch: {
      benchy: 'Overhangs on the hull, the bridge over the cabin, fine details on the chimney',
      'orca-cube': 'Dimensions: measure the sides with calipers, corners and lettering',
      'voron-cube': 'Clean edges, holes and the lettering on top',
      tolerance: 'Fit: which pin still turns',
      stringhell: 'Strings between the spikes',
    },
    check: {
      benchy: 'Look under the bow and at the arch over the cabin. If something sags, choose “Overhangs sag”.',
      'orca-cube':
        'Measure the three sides and compare them with the size in the slicer. If the base is wider than the rest, choose “Elephant foot”.',
      'voron-cube': 'Are the edges straight and the holes round? Bulges at the corners point to too much material.',
      tolerance:
        'Turn the pins: the tightest one that still moves shows the clearance you need. The fit calibration enters it for you.',
      stringhell:
        'If there are strings between the spikes, choose “Strings”. The retraction calibration finds the right value.',
    },
    next: {
      tolerance: 'Calibrate fit',
      stringhell: 'Calibrate retraction',
    },
  },
};
