// Lernmodelle (B9): Gruppe „Zum Lernen“ im Testmodell-Picker, „Darauf achten“ und Hinweis nach dem Druck.
// Schlüssel je Modell = id aus backend/app/samples.py (learn=True).
export default {
  learnmodels: {
    group: 'Zum Lernen',
    group_text: 'Jedes Modell zeigt eine Sache. Nach dem Druck sagt Plateful, worauf du schauen sollst.',
    more: 'Weitere Testmodelle',
    watch_label: 'Darauf achten:',
    check_label: 'Lernmodell {name}:',
    watch: {
      benchy: 'Überhänge am Rumpf, Brücke über der Kabine, feine Details am Schornstein',
      'orca-cube': 'Maße: Seiten mit dem Messschieber nachmessen, Ecken und Schrift',
      'voron-cube': 'Saubere Kanten, Löcher und Schrift oben',
      tolerance: 'Passung: welcher Stift sich noch drehen lässt',
      stringhell: 'Fäden zwischen den Spitzen',
    },
    check: {
      benchy:
        'Schau unter den Bug und auf den Bogen über der Kabine. Hängt etwas durch, wähle „Überhänge hängen durch“.',
      'orca-cube':
        'Miss die drei Seiten nach und vergleich sie mit der Größe im Slicer. Ist der Fuß breiter als der Rest, wähle „Elefantenfuß“.',
      'voron-cube': 'Sind die Kanten gerade und die Löcher rund? Wülste an den Ecken deuten auf zu viel Material.',
      tolerance:
        'Dreh die Stifte: Der engste, der sich noch bewegt, zeigt das nötige Spiel. Die Passung-Kalibrierung trägt es für dich ein.',
      stringhell:
        'Zieht es Fäden zwischen den Spitzen, wähle „Fäden“. Die Rückzug-Kalibrierung findet den passenden Wert.',
    },
    next: {
      tolerance: 'Passung kalibrieren',
      stringhell: 'Rückzug kalibrieren',
    },
  },
};
