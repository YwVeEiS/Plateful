// Anycubic im LAN-Modus (Kobra S1 / S1 Max und Familie), experimentell.
export default {
  anycubic: {
    experimental:
      'Anycubic im LAN-Modus ist experimentell: Plateful wurde dafür noch nicht an einem echten Drucker getestet. Rückmeldungen helfen sehr.',
    lan_note:
      'Am Drucker muss der LAN-Modus an sein (Einstellungen → Netzwerk → LAN-Modus). Der Drucker ist dann nicht mehr in der Anycubic-Cloud und der App erreichbar.',
    rinkhals: 'Rinkhals-Firmware',
    rinkhals_hint:
      'Nur wenn auf dem Drucker Rinkhals läuft: Plateful verbindet sich dann über Moonraker statt über den LAN-Modus.',
    connect_text:
      'Plateful verbindet sich über den LAN-Modus des Druckers, eingeben musst du nichts. Diese Anbindung ist noch experimentell.',
    lan_text: 'Der Drucker ist noch nicht im LAN-Modus. So schaltest du ihn ein:',
    lan_1: 'Am Drucker: Einstellungen → Netzwerk.',
    lan_2: '„LAN-Modus“ einschalten und bestätigen.',
    lan_3:
      'Hinweis: Der Drucker verschwindet dann aus der Anycubic-Cloud und der App. Zurück geht es mit demselben Schalter.',
  },
  errors: {
    lan_mode_off: 'Der LAN-Modus ist am Drucker aus (Einstellungen → Netzwerk → LAN-Modus).',
    printer_not_supported: 'Dieser Drucker bietet keine LAN-Anmeldung an. Ist die Firmware aktuell?',
    mapping_external_mixed: 'Die externe Spule lässt sich nicht mit der ACE in einem Druck mischen.',
    not_while_idle: 'Das nimmt der Drucker nur während eines Drucks an.',
  },
};
