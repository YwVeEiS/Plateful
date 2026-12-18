// Automatisches Nachladen: Spule leer, der Drucker nimmt das gleiche Filament aus einem anderen Slot (U1, AMS-Ersatzspule).
export default {
  printers: {
    stage: {
      refilling: 'Lädt Filament nach',
    },
    refill: {
      now: 'Slot {from} ist leer. Der Drucker nimmt das gleiche Filament aus Slot {to} und druckt gleich von selbst weiter. Du musst nichts tun.',
      now_same:
        'Slot {from} ist leer. Der Drucker lädt das neue Filament und druckt gleich von selbst weiter. Du musst nichts tun.',
      now_unknown:
        'Eine Spule ist leer. Der Drucker nimmt das gleiche Filament aus einem anderen Slot und druckt gleich von selbst weiter. Du musst nichts tun.',
      done: 'Slot {from} war leer, jetzt druckt er mit Slot {to} weiter.',
    },
  },
  notify: {
    kind_refill: 'Filament nachgeladen',
  },
};
