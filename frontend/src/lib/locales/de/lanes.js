// Filament-Fächer von Hand (Klipper-Drucker mit Filamentwechsler, den Klipper nicht meldet), lib/lanes.js.
export default {
  printers: {
    lanes: 'Filament-Fächer',
    lanes_hint:
      '0 bis 16, leer = automatisch (ein Fach je Extruder). Für Filamentwechsler, die Plateful nicht selbst erkennt. Der Drucker kann die Fächer nicht tauschen: Filament 1 kommt aus Fach 1, Filament 2 aus Fach 2 usw.',
  },
  errors: {
    lane_order:
      'Dieser Drucker kann die Fächer nicht tauschen: Filament 1 muss aus Fach 1 kommen, Filament 2 aus Fach 2 usw.',
  },
  precheck: {
    lanes: 'Filament {n} liegt nicht im passenden Fach.',
    lanes_why:
      'Dieser Drucker kann die Fächer nicht tauschen. Filament 1 muss aus Fach 1 kommen, Filament 2 aus Fach 2 usw. Sonst startet der Druck nicht. Ordne die Fächer passend zu oder lege die Spulen um.',
    fix_lanes: 'Fach je Filament zuordnen',
  },
};
