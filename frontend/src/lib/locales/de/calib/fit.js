// Kalibrierung K2: Passung (Toleranz) und Maßhaltigkeit (Schrumpfung).
export default {
  adv: {
    f: {
      xy_hole_compensation: 'Lochausgleich',
    },
  },
  profiles: {
    f: {
      filament_shrink: 'Schrumpfausgleich XY',
      filament_shrinkage_compensation_z: 'Schrumpfausgleich Z',
    },
  },
  errors: {
    measure_missing: 'Bitte X und Y eintragen.',
    measure_range: 'Das Ergebnis liegt außerhalb von 90 bis 110 %. Bitte die Maße prüfen.',
    measure_range_x: 'X weicht mehr als 3 % vom Sollmaß ab. Vertippt? Sonst bitte neu messen.',
    measure_range_y: 'Y weicht mehr als 3 % vom Sollmaß ab. Vertippt? Sonst bitte neu messen.',
    measure_range_z: 'Z weicht mehr als 3 % vom Sollmaß ab. Vertippt? Sonst bitte neu messen.',
    fit_missing: 'Für dieses Material gibt es noch keinen Passungstest auf diesem Drucker.',
  },
  calib: {
    pin: 'Stift',
    hole: 'Loch {n}',
    pick_fit: 'In welches Loch passt der Stift gerade noch? Das engste antippen.',
    pick_fit_hint:
      'Den Sechskant-Stift aus dem letzten Loch drücken und in die Löcher stecken, vom weitesten zum engsten. Er soll ohne Gewalt hineingehen und sich drehen lassen. Die Zahl unter dem Loch ist das Spiel je Seite.',
    decimal: ',',
    pick_shrink: 'Miss das Kreuz mit dem Messschieber und trag die Maße ein.',
    pick_shrink_hint:
      'Erst ganz abkühlen lassen. X ist der Arm mit der Kerbe am Ende. Etwa in halber Höhe messen, nicht am untersten Rand.',
    shrink_tools: 'Zum Auswerten brauchst du einen Messschieber.',
    shrink_pla: 'Bei PLA und PETG meist unnötig: Sie schrumpfen kaum. Lohnt sich vor allem bei ASA, ABS, PA und PC.',
    measure_drawing: 'Messkreuz von oben mit den Maßen X und Y',
    measure_hint: 'Gemessen über die ganze Länge der Arme, von Ende zu Ende. Z ist die Höhe.',
    measure_x: 'X (Arm mit Kerbe)',
    measure_y: 'Y',
    measure_z: 'Z (Höhe)',
    measure_nominal: 'Soll {v} mm',
    measure_number: 'Bitte nur Zahlen eintragen, z. B. 99,6.',
    measure_calc: 'Berechnen',
    fit_result: 'Spiel für Passungen: {v} je Seite',
    fit_save: 'Speichern',
    fit_saved: 'Gespeichert: {v} Spiel je Seite für {material} auf {printer}.',
    fit_use:
      'Beim Konstruieren: So viel Luft je Seite einplanen, damit Teile ineinanderpassen. Beim Drucken eines Modells kannst du den Wert mit „Für dieses Modell übernehmen“ als Lochausgleich nutzen.',
    fit_now_sub: 'Spiel je Seite, aus dem Passungstest',
    fit_known: 'Gemessen: {v} Spiel je Seite',
    fit_hint_title: 'Lochausgleich aus dem Passungstest aktiv',
    fit_offer: 'Passungstest: {v} mm Spiel für {material}',
    fit_offer_text:
      'Für Teile, die ineinander passen sollen und ohne Spiel konstruiert sind: Löcher werden um diesen Wert größer.',
    fit_take: 'Für dieses Modell übernehmen',
    fit_taken: 'Lochausgleich für dieses Modell übernommen.',
    kind: {
      fit: 'Passung',
      shrink: 'Schrumpfung',
    },
    explain: {
      fit: 'Ein Riegel mit sechs Löchern und ein Stift. Das engste Loch, in das der Stift passt, zeigt das Spiel, das dein Drucker braucht.',
      shrink: 'Ein Kreuz von 100 × 100 mm. Du misst es nach und Plateful gleicht die Schrumpfung des Materials aus.',
    },
    value: {
      xy_hole_compensation: 'Spiel für Passungen',
      filament_shrink: 'Schrumpfausgleich XY',
      filament_shrinkage_compensation_z: 'Schrumpfausgleich Z',
    },
  },
};
