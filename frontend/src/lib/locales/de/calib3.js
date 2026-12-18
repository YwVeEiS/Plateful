// Kalibrierung K2: Passung (Toleranz).
export default {
  adv: {
    f: {
      xy_hole_compensation: 'Lochausgleich',
    },
  },
  errors: {
    fit_missing: 'Für dieses Material gibt es noch keinen Passungstest auf diesem Drucker.',
  },
  calib: {
    pin: 'Stift',
    hole: 'Loch {n}',
    pick_fit: 'In welches Loch passt der Stift gerade noch? Das engste antippen.',
    pick_fit_hint: 'Den Sechskant-Stift aus dem letzten Loch drücken und in die Löcher stecken, vom weitesten zum engsten. Er soll ohne Gewalt hineingehen und sich drehen lassen. Die Zahl unter dem Loch ist das Spiel je Seite.',
    fit_result: 'Spiel für Passungen: {v} je Seite',
    fit_save: 'Speichern',
    fit_saved: 'Gespeichert: {v} Spiel je Seite für {material} auf {printer}.',
    fit_use: 'Beim Konstruieren: So viel Luft je Seite einplanen, damit Teile ineinanderpassen. Beim Drucken eines Modells kannst du den Wert mit „Für dieses Modell übernehmen“ als Lochausgleich nutzen.',
    fit_now_sub: 'Spiel je Seite, aus dem Passungstest',
    fit_known: 'Gemessen: {v} Spiel je Seite',
    fit_hint_title: 'Lochausgleich aus dem Passungstest aktiv',
    fit_offer: 'Passungstest: {v} mm Spiel für {material}',
    fit_offer_text: 'Für Teile, die ineinander passen sollen und ohne Spiel konstruiert sind: Löcher werden um diesen Wert größer.',
    fit_take: 'Für dieses Modell übernehmen',
    fit_taken: 'Lochausgleich für dieses Modell übernommen.',
    kind: {
      fit: 'Passung',
    },
    explain: {
      fit: 'Ein Riegel mit sechs Löchern und ein Stift. Das engste Loch, in das der Stift passt, zeigt das Spiel, das dein Drucker braucht.',
    },
    value: {
      xy_hole_compensation: 'Spiel für Passungen',
    },
  },
};
