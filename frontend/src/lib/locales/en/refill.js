// Automatic refill: a spool ran out, the printer takes the same filament from another slot (U1, AMS backup spool).
export default {
  printers: {
    stage: {
      refilling: 'Refilling filament',
    },
    refill: {
      now: 'Slot {from} ran out. The printer takes the same filament from slot {to} and carries on by itself. Nothing to do.',
      now_same: 'Slot {from} ran out. The printer loads the new filament and carries on by itself. Nothing to do.',
      now_unknown:
        'A spool ran out. The printer takes the same filament from another slot and carries on by itself. Nothing to do.',
      done: 'Slot {from} ran out, it now prints from slot {to}.',
    },
  },
  notify: {
    kind_refill: 'Filament refilled',
  },
};
