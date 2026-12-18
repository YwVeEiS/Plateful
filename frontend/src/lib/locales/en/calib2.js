// Calibration K1: retraction (length, speed) and max volumetric speed.
export default {
  trouble: {
    tip_calibrate_retract: '“Calibrate retraction” finds the shortest length without strings.',
    calibrate_retract: 'Calibrate retraction',
  },
  profiles: {
    f: {
      filament_retraction_speed: 'Retraction speed',
    },
  },
  calib: {
    optional: 'optional',
    retract_after_pa: 'Best after pressure advance: with good PA a short retraction is often enough.',
    mvs_time: 'The time shown is an estimate, the upper part prints faster.',
    mvs_warn: 'Stay close. If the wall gets holes you can cancel, the result is already there.',
    pick_retract: 'Which is the lowest spot without strings between the pillars? Tap it.',
    pick_retract_hint:
      'Measure the height from the plate with a ruler. Each notch is 1 mm. Prefer the smallest clean value.',
    pick_retract_speed: 'Which spot has the fewest strings and no gaps at the seams? Tap it.',
    pick_retract_speed_hint: 'Measure the height from the plate with a ruler. Each notch is 1 mm.',
    pick_mvs: 'From which height does the wall get dull, rough or holey? Tap the first such spot.',
    pick_mvs_hint:
      'Measure the height from the plate with a ruler: 1 mm = 1 step. 15 % less is applied to leave headroom. Glossy all the way up? Then tap the top spot.',
    kind: {
      retract: 'Retraction',
      retract_speed: 'Retraction speed',
      mvs: 'Max volumetric speed',
    },
    explain: {
      retract:
        'Two pillars, more retraction with every millimetre of height. Where no strings are left, the length is right.',
      retract_speed: 'Two pillars, faster retraction with every millimetre of height, same length.',
      mvs: 'A vase printed faster and faster towards the top. Where the wall gets dull, the nozzle can’t melt more.',
    },
    value: {
      filament_retraction_length: 'Retraction',
      filament_retraction_speed: 'Retraction speed',
      filament_max_volumetric_speed: 'Max volumetric speed',
    },
  },
};
