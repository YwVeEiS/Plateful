// Lernpfad (B5): Erste Schritte mit Haken, die sich selbst setzen. Namen der Kalibrierungen kommen aus calib.kind.
export default {
  more: {
    learn: 'Erste Schritte',
  },
  errors: {
    learn_step_unknown: 'Diesen Schritt gibt es nicht.',
  },
  learn: {
    title: 'Erste Schritte',
    intro: 'Was als Nächstes sinnvoll ist. Die Haken setzen sich von selbst, sobald du den Schritt gemacht hast.',
    progress: '{done} von {total} erledigt',
    next: 'Als Nächstes',
    all_done: 'Alles erledigt. Du kennst jetzt die wichtigsten Schritte.',
    open_all: 'Alle Schritte',
    hide: 'Ausblenden',
    hide_text:
      'Die Karte verschwindet von der Druckerseite. Unter Mehr → Erste Schritte kannst du sie wieder einschalten.',
    show_card: 'Auf der Druckerseite zeigen',
    show_card_text: 'Gilt nur für dein Konto.',
    done: 'Erledigt',
    skip: 'Überspringen',
    unskip: 'Wieder aufnehmen',
    skipped: 'Übersprungen',
    result: '{value} · {material} · {printer}',
    group: {
      start: 'Start',
      calibrate: 'Kalibrieren',
      practice: 'Üben',
    },
    group_text: {
      calibrate:
        'In dieser Reihenfolge, je Material. Die Werte landen im eigenen Filamentprofil des Slots, nicht im Drucker.',
    },
    step: {
      printer: 'Drucker einrichten',
      test_print: 'Testwürfel drucken',
      own_model: 'Erstes eigenes Modell',
      supports: 'Druck mit Stützen',
      brim: 'Druck mit Brim',
      multicolor: 'Mehrfarbig drucken',
      rated_good: 'Erster Druck mit „gut“ bewertet',
    },
    text: {
      printer: 'Plateful sucht deinen Drucker im Netz und prüft die Verbindung.',
      test_print: 'Ein kleiner Würfel zeigt in wenigen Minuten, ob Haftung, Maße und Kanten stimmen.',
      own_model: 'Lade eine STL- oder 3MF-Datei hoch oder hol dir ein Modell über einen Link.',
      supports: 'Für Teile mit Überhängen: Stützen auf „Auto“ stellen. Plateful zeigt rot, wo sie nötig sind.',
      brim: 'Ein Rand hält kleine oder hohe Teile und Materialien wie ABS und ASA besser auf der Platte.',
      multicolor: 'Teile oder Flächen einfärben und mit mehreren Slots drucken.',
      rated_good: 'Nach dem Druck kurz bewerten. Bei „schlecht“ hilft Plateful bei der Ursache.',
    },
    action: {
      printer: 'Einrichten',
      test_print: 'Testmodell wählen',
      own_model: 'Modell wählen',
      supports: 'Modell wählen',
      brim: 'Modell wählen',
      multicolor: 'Modell wählen',
      rated_good: 'Zu den Drucken',
      calibrate: 'Jetzt kalibrieren',
    },
    slots: 'Slots',
    slots_text: 'Was im Slot liegt, zeigt der Drucker. Kalibrierungen gelten je Slot und Material.',
    slot_open: '{material} in {slot} ist noch nicht kalibriert',
    slot_done: 'Kalibriert: {tests}',
    slot_where: '{printer} · {slot}',
  },
};
