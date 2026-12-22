// Kalibrierung K3: Überhang und Brücke → persönliche Grenzen für die smarten Einstellungen.
export default {
  smart: {
    limits: 'Mit deinen Grenzen aus dem Überhangtest ({a} Überhang, {b} Brücke).',
  },
  calib: {
    overhang_fins: 'Überhänge (Winkel von der Senkrechten)',
    overhang_bridges: 'Brücken (Länge)',
    pick_overhang_both:
      'Was ist noch sauber gedruckt? Den letzten sauberen Überhang und die längste saubere Brücke antippen.',
    pick_overhang_hint:
      'Sauber heißt: glatte Unterseite, keine hängenden oder ausgefransten Linien, Kante noch in Form. Leicht raue Stellen sind in Ordnung. Im Zweifel den Schritt davor nehmen.',
    pick_overhang_start: 'Zuerst einen Überhang und eine Brücke antippen.',
    pick_overhang: 'Jetzt noch den letzten sauberen Überhang antippen.',
    pick_bridge: 'Jetzt noch die längste saubere Brücke antippen.',
    overhang_result: 'Deine Grenzen: {a} Überhang, {b} Brücke',
    overhang_capped:
      '{a} sahen sauber aus, gespeichert werden höchstens {max}: Darüber würde ein Fehler beim Auswählen Drucke ohne nötige Stützen ergeben.',
    overhang_warn: 'Die smarten Einstellungen setzen damit weniger Stützen. Lieber etwas vorsichtig wählen.',
    overhang_saved: 'Gespeichert: {a} Überhang und {b} Brücke für {material} auf {printer}.',
    overhang_use:
      'Die smarten Einstellungen beim Drucken nehmen ab jetzt diese Grenzen statt der festen (55° und 20 mm). So gibt es weniger unnötige Stützen. Die Drucker-Profile bleiben, wie sie sind.',
    overhang_now_sub: 'Aus dem Überhang- und Brückentest',
    overhang_known: 'Gemessen: {v}',
    kind: {
      overhang: 'Überhang und Brücke',
    },
    explain: {
      overhang:
        'Finnen mit Überhängen von 30 bis 70° und Brücken von 10 bis 50 mm, ohne Stützen gedruckt. Was sauber wird, sind die Grenzen deines Druckers mit diesem Material.',
    },
    value: {
      overhang_angle: 'Überhang',
      bridge_length: 'Brücke',
      overhang_limits: 'Überhang · Brücke',
    },
  },
};
