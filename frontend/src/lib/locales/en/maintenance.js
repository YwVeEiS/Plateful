// Maintenance reminders on the printer page (B6): bed, nozzle/wiper, rods/belts, hotend swap.
export default {
  maint: {
    title: 'Maintenance',
    footer: 'Rough values. Only prints that ran through Plateful count. “Done” resets the counter.',
    task_bed: 'Clean the build plate',
    task_nozzle: 'Check nozzle and wiper',
    task_motion: 'Check rods and belts',
    task_hotend: 'Hotend swapped',
    unit_prints: '{n} prints',
    unit_hours: '{n} h',
    count: '{used} of {interval}',
    due: 'Due',
    due_adhesion: 'Due · adhesion problem on the last print',
    off: 'no reminder',
    swapped_at: 'Last on {date}',
    never_swapped: 'Not recorded yet',
    last_done: 'Last done: {date}',
    last_swapped: 'Last swapped: {date}',
    mark_done: 'Done',
    mark_swapped: 'Swapped',
    done_toast: 'Checked off. The counter starts over.',
    how_bed:
      'Take the plate off, wash it with warm water and dish soap and dry it well. Then don’t touch the print surface with your fingers: grease from skin is the most common reason prints stop sticking.',
    how_nozzle:
      'Heat the nozzle and clean the outside with a brass brush. Check the wiper (silicone or brush strip) for filament bits and replace worn parts. Stringing and blobs often come from a dirty nozzle.',
    how_motion:
      'Turn the printer off. Wipe the rods or rails with a dry cloth and lubricate them lightly as the manufacturer’s manual says. Check the belts: tight, not frayed, no missing teeth.',
    how_hotend:
      'Record here when you swapped the nozzle or hotend. A test print is worth it afterwards, and with a new nozzle also calibrating flow and pressure advance.',
    hotend_offset:
      'On the U1, calibrate the tool offset again at the printer after the swap (printer menu), or the colours won’t line up exactly.',
    hotend_offset_toast: 'Recorded. Remember: calibrate the tool offset at the printer.',
    adhesion_hint:
      'The last print had problems with adhesion, the first layer or warping. That often comes from a greasy bed.',
    interval_prints: 'Remind every … prints',
    interval_hours: 'Remind every … hours',
    interval_hint: 'Rough value: {n}. 0 means no reminder.',
    interval_reset: 'Use the rough value',
  },
  notify: {
    kind_maintenance: 'Maintenance due',
  },
  trouble: {
    bed_maintenance: 'Adhesion problems often come from a greasy bed.',
    bed_maintenance_open: 'Bed maintenance',
  },
};
