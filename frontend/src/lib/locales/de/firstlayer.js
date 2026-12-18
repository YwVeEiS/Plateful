// Blick auf die erste Schicht (B7): Kamerabild nach Schicht 1, Vergleich zu hoch / gut / zu tief, Hilfe.
export default {
  firstlayer: {
    title: 'Erste Schicht',
    switch: 'Erste Schicht ansehen',
    switch_hint: 'Nach der ersten Schicht kommt eine Mitteilung mit Kamerabild.',
    waiting: 'Bild kommt nach der ersten Schicht.',
    ready: 'Erste Schicht fertig: so sieht sie aus',
    ready_no_camera: 'Erste Schicht fertig: schau sie dir am Drucker an',
    open: 'Ansehen',
    picture: 'Kamerabild der ersten Schicht',
    no_picture:
      'Kein Kamerabild. Schau dir die erste Schicht direkt am Drucker an, am besten von schräg oben mit Licht.',
    compare: 'Vergleich',
    too_high: 'Zu hoch',
    too_high_text: 'Runde Linien mit Lücken, lösen sich leicht.',
    good: 'Gut',
    good_text: 'Flache Linien, die sich berühren. Glatte, geschlossene Fläche.',
    too_low: 'Zu tief',
    too_low_text: 'Breitgequetscht, rau, Rillen oder durchsichtig.',
    looks_good: 'Sieht gut aus',
    looks_bad: 'Sieht schlecht aus',
    good_toast: 'Prima. Der Druck läuft weiter.',
    bad_title: 'Was jetzt?',
    bad_text:
      'Eine schlechte erste Schicht wird selten besser. Am besten jetzt abbrechen, das spart Filament und Zeit.',
    tip_bed: 'Druckbett reinigen: warmes Wasser und Spülmittel, danach nicht mehr mit den Fingern anfassen.',
    tip_slow: 'Erste Schicht langsamer drucken (unter Erweitert beim Drucken) und das Bett etwas wärmer.',
    tip_zoffset:
      'Sind die Linien überall gleich zu rund oder zu platt, stimmt der Düsenabstand nicht. Den stellst du am Drucker ein (Z-Offset), nicht in Plateful.',
    cancel: 'Druck abbrechen',
    cancel_sure: 'Wirklich abbrechen?',
    keep: 'Weiterdrucken',
    cancelled: 'Druck abgebrochen.',
  },
  appearance: {
    firstlayer_header: 'Erste Schicht',
    firstlayer_on: 'Erste Schicht ansehen',
    firstlayer_footer:
      'Nach der ersten Schicht jedes Drucks eine Mitteilung mit Kamerabild und Vergleichsbildern. Auf der Druckerseite lässt es sich je Druck ein- oder ausschalten.',
  },
  notify: {
    kind_first_layer: 'Erste Schicht fertig',
  },
};
