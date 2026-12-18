// QIDI Box (QIDI Plus4, Q2, Max4), experimentell.
export default {
  qidi: {
    experimental:
      'Die QIDI Box ist experimentell: Plateful wurde dafür noch nicht an einem echten Drucker getestet. Rückmeldungen helfen sehr.',
    mapping_note:
      'Beim Druckstart legt Plateful im Drucker fest, aus welchem Fach jedes Filament kommt. Diese Zuordnung bleibt im Drucker gespeichert, auch für spätere Drucke vom Display, bis sie wieder geändert wird.',
    max4_note:
      'Für die QIDI Max4 bringt Plateful noch kein Druckerprofil mit. Hol es dir aus einem aktuellen OrcaSlicer oder QIDI Studio und lade es unter Mehr → Profile hoch.',
    lanes_box: 'Die Fächer der QIDI Box erkennt Plateful selbst.',
  },
  errors: {
    box_too_many_filaments: 'Die QIDI Box nimmt höchstens {max} Filamente in einem Druck.',
  },
};
