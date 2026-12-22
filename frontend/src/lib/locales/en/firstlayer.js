// Look at the first layer (B7): camera frame after layer 1, compare too high / good / too low, help.
export default {
  firstlayer: {
    title: 'First layer',
    switch: 'Look at the first layer',
    switch_hint: 'After the first layer you get a notification with a camera picture.',
    waiting: 'The picture comes after the first layer.',
    ready: 'First layer done: this is how it looks',
    ready_no_camera: 'First layer done: have a look at the printer',
    open: 'Look',
    picture: 'Camera picture of the first layer',
    no_picture: 'No camera picture. Look at the first layer at the printer, best from slightly above with some light.',
    compare: 'Compare',
    too_high: 'Too high',
    too_high_text: 'Round lines with gaps, come off easily.',
    good: 'Good',
    good_text: 'Flat lines that touch. A smooth, closed surface.',
    too_low: 'Too low',
    too_low_text: 'Squashed, rough, ridges or see-through.',
    looks_good: 'Looks good',
    looks_bad: 'Looks bad',
    good_toast: 'Great. The print goes on.',
    bad_title: 'What now?',
    bad_text: 'A bad first layer rarely gets better. Best cancel now, that saves filament and time.',
    tip_bed: "Clean the bed: warm water and dish soap, then don't touch it with your fingers.",
    tip_slow: 'Print the first layer slower (under Advanced when printing) and the bed a little warmer.',
    tip_zoffset:
      'If the lines are too round or too flat everywhere, the nozzle distance is off. You set it at the printer (Z offset), not in Plateful.',
    cancel: 'Cancel print',
    cancel_sure: 'Really cancel?',
    keep: 'Keep printing',
    cancelled: 'Print cancelled.',
  },
  appearance: {
    firstlayer_header: 'First layer',
    firstlayer_on: 'Look at the first layer',
    firstlayer_footer:
      'After the first layer of every print, a notification with a camera picture and comparison pictures. On the printer page you switch it on or off per print.',
  },
  notify: {
    kind_first_layer: 'First layer done',
  },
};
