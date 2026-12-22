// Kalibrierung K1: Rückzug (Länge, Geschwindigkeit) und maximaler Volumenstrom.
export default {
  trouble: {
    tip_calibrate_retract: 'Mit „Rückzug kalibrieren“ findest du die kürzeste Länge ohne Fäden.',
    calibrate_retract: 'Rückzug kalibrieren',
  },
  profiles: {
    f: {
      filament_retraction_speed: 'Rückzugsgeschwindigkeit',
    },
  },
  calib: {
    optional: 'optional',
    retract_after_pa: 'Am besten erst nach Pressure Advance: Mit gutem PA reicht oft wenig Rückzug.',
    mvs_time: 'Die angezeigte Zeit ist geschätzt, oben druckt der Test schneller.',
    mvs_warn: 'Bleib in der Nähe. Wird die Wand löchrig, kannst du abbrechen, das Ergebnis steht dann schon fest.',
    pick_retract: 'Welche Stelle ist die unterste ohne Fäden zwischen den Säulen? Antippen.',
    pick_retract_hint:
      'Miss die Höhe mit dem Lineal ab der Druckplatte. Jede Kerbe ist 1 mm. Lieber den kleinsten Wert nehmen, der sauber ist.',
    pick_retract_speed: 'Welche Stelle hat die wenigsten Fäden und keine Lücken an den Nähten? Antippen.',
    pick_retract_speed_hint: 'Miss die Höhe mit dem Lineal ab der Druckplatte. Jede Kerbe ist 1 mm.',
    pick_mvs: 'Ab welcher Höhe wird die Wand matt, rau oder löchrig? Die erste solche Stelle antippen.',
    pick_mvs_hint:
      'Miss die Höhe mit dem Lineal ab der Druckplatte: 1 mm = 1 Stufe. Übernommen werden 15 % weniger, damit Luft bleibt. Bis oben alles glänzend? Dann die oberste Stelle antippen.',
    kind: {
      retract: 'Rückzug',
      retract_speed: 'Rückzugsgeschwindigkeit',
      mvs: 'Max. Volumenstrom',
    },
    explain: {
      retract: 'Zwei Säulen, je Millimeter Höhe mehr Rückzug. Wo keine Fäden mehr ziehen, passt die Länge.',
      retract_speed: 'Zwei Säulen, je Millimeter Höhe schnellerer Rückzug bei gleicher Länge.',
      mvs: 'Eine Vase, die nach oben immer schneller gedruckt wird. Wo die Wand matt wird, schafft die Düse nicht mehr Material.',
    },
    value: {
      filament_retraction_length: 'Rückzug',
      filament_retraction_speed: 'Rückzugsgeschwindigkeit',
      filament_max_volumetric_speed: 'Max. Volumenstrom',
    },
  },
};
