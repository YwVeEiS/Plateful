// Wartungserinnerungen auf der Druckerseite (B6): Bett, Düse/Wischer, Stangen/Riemen, Hotend-Tausch.
export default {
  maint: {
    title: 'Wartung',
    footer: 'Richtwerte. Gezählt werden nur Drucke, die über Plateful liefen. „Erledigt“ setzt den Zähler zurück.',
    task_bed: 'Druckbett reinigen',
    task_nozzle: 'Düse und Wischer prüfen',
    task_motion: 'Stangen und Riemen prüfen',
    task_hotend: 'Hotend getauscht',
    unit_prints: '{n} Drucke',
    unit_hours: '{n} h',
    count: '{used} von {interval}',
    due: 'Fällig',
    due_adhesion: 'Fällig · Haftungsproblem beim letzten Druck',
    off: 'keine Erinnerung',
    swapped_at: 'Zuletzt am {date}',
    never_swapped: 'Noch nicht eingetragen',
    last_done: 'Zuletzt erledigt: {date}',
    last_swapped: 'Zuletzt getauscht: {date}',
    mark_done: 'Erledigt',
    mark_swapped: 'Getauscht',
    done_toast: 'Abgehakt. Der Zähler beginnt von vorn.',
    how_bed:
      'Platte abnehmen und mit warmem Wasser und Spülmittel waschen, gut abtrocknen. Danach die Druckfläche nicht mehr mit den Fingern anfassen: Fett von der Haut ist der häufigste Grund, warum Drucke nicht mehr halten.',
    how_nozzle:
      'Düse aufheizen und von außen mit einer Messingbürste säubern. Den Wischer (Silikon- oder Bürstenstreifen) auf Filamentreste prüfen und abgenutzte Teile tauschen. Fadenziehen und Klümpchen kommen oft von einer verschmutzten Düse.',
    how_motion:
      'Drucker ausschalten. Führungsstangen bzw. Schienen mit einem trockenen Tuch abwischen und laut Anleitung des Herstellers dünn schmieren. Riemen prüfen: straff, nicht ausgefranst, keine Zähne verloren.',
    how_hotend:
      'Trag hier ein, wenn du die Düse oder das Hotend getauscht hast. Danach lohnt sich ein Testdruck, bei neuer Düse auch die Kalibrierung von Fluss und Druckvorschub.',
    hotend_offset:
      'Beim U1 nach dem Tausch den Werkzeug-Versatz am Drucker neu kalibrieren (Menü am Drucker), sonst passen die Farben nicht genau aufeinander.',
    hotend_offset_toast: 'Eingetragen. Denk daran: Werkzeug-Versatz am Drucker neu kalibrieren.',
    adhesion_hint:
      'Beim letzten Druck gab es Probleme mit der Haftung, der ersten Schicht oder Verzug. Das kommt oft von einem fettigen Bett.',
    interval_prints: 'Erinnern alle … Drucke',
    interval_hours: 'Erinnern alle … Stunden',
    interval_hint: 'Richtwert: {n}. 0 heißt: keine Erinnerung.',
    interval_reset: 'Richtwert verwenden',
  },
  notify: {
    kind_maintenance: 'Wartung fällig',
  },
  trouble: {
    bed_maintenance: 'Haftungsprobleme kommen oft von einem fettigen Bett.',
    bed_maintenance_open: 'Zur Bett-Wartung',
  },
};
