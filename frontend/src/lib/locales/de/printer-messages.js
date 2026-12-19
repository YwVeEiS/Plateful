// „Was bedeutet diese Meldung?“ (B2): Erklärungen zu Meldungen des Druckers auf der Druckerkarte.
// HMS-Texte der Bambu-Drucker kommen vom Backend (aus Bambu Studio), hier die Schritte je Bereich
// und die häufigen Klipper-Meldungen.
export default {
  report: {
    what_to_do: 'Was tun?',
    wiki: 'Im Bambu-Wiki nachlesen',
    code: 'Code {code}',
    original: 'Meldung des Druckers: {raw}',
    heater: {
      nozzle: 'Düse',
      nozzle_n: 'Düse {n}',
      bed: 'Heizbett',
    },
    topic: {
      nozzle_heater: {
        s1: 'Drucker ausschalten und die Düse abkühlen lassen.',
        s2: 'Prüfen, ob das Kabel am Hotend fest steckt und nicht beschädigt ist.',
        s3: 'Kommt die Meldung wieder, im Wiki nachlesen oder den Support fragen.',
      },
      bed_heater: {
        s1: 'Drucker aus- und wieder einschalten.',
        s2: 'Prüfen, ob das Kabel unter dem Druckbett fest steckt und nicht eingeklemmt ist.',
        s3: 'Kommt die Meldung wieder, im Wiki nachlesen.',
      },
      fan: {
        s1: 'Drucker ausschalten und den Lüfter auf Fäden oder Staub prüfen.',
        s2: 'Lüfter vorsichtig von Hand drehen: Er muss sich leicht bewegen.',
        s3: 'Prüfen, ob der Stecker des Lüfters fest sitzt.',
      },
      plate: {
        s1: 'Druckplatte abnehmen, Bett und Platte von Resten befreien und wieder flach auflegen.',
        s2: 'Prüfen, ob unter der Platte etwas liegt und die Düse sauber ist.',
        s3: 'Danach den Druck fortsetzen oder neu starten.',
      },
      motion: {
        s1: 'Prüfen, ob sich der Druckkopf frei bewegen lässt und nichts im Weg ist.',
        s2: 'Riemen prüfen: Sie sollten gespannt sein und nicht durchhängen.',
        s3: 'Danach am Drucker die Kalibrierung laufen lassen.',
      },
      ams: {
        s1: 'Filament im genannten Slot prüfen: Spule frei drehbar, Faden nicht verheddert oder gerissen.',
        s2: 'Schlauch zwischen AMS und Druckkopf auf Knicke prüfen, das Filamentende gerade abschneiden.',
        s3: 'Filament neu einlegen und am Drucker „Fortsetzen“ wählen.',
      },
      camera: {
        s1: 'Den Druck ansehen: Sieht alles gut aus, am Drucker fortsetzen.',
        s2: 'Ist etwas schiefgegangen, den Druck abbrechen und die Platte reinigen.',
        s3: 'Kamera und Laser vorsichtig sauber wischen.',
      },
      general: {
        s1: 'Den Hinweis am Display des Druckers lesen und befolgen.',
        s2: 'Hilft das nicht: Drucker aus- und wieder einschalten.',
        s3: 'Kommt die Meldung wieder, im Wiki nachlesen.',
      },
    },
    klipper: {
      thermal_runaway: {
        text: 'Die Temperatur ist aus dem Ruder gelaufen, der Drucker hat zur Sicherheit abgeschaltet.',
        s1: 'Drucker abkühlen lassen und prüfen, ob Temperaturfühler und Heizung fest sitzen.',
        s2: 'Lüfter prüfen: Bläst er direkt auf die Düse, kann sie nicht warm bleiben.',
        s3: 'Danach den Drucker neu starten.',
      },
      heater_not_heating: {
        text: '{heater} heizt nicht schnell genug. Zur Sicherheit hat der Drucker abgeschaltet.',
        s1: 'Drucker neu starten und noch einmal aufheizen.',
        s2: 'Prüfen, ob Heizung und Temperaturfühler fest sitzen und die Kabel heil sind.',
        s3: 'Bei der Düse: Silikonsocke aufziehen und prüfen, ob der Lüfter direkt auf die Düse bläst.',
      },
      thermistor: {
        text: 'Der Drucker misst eine unmögliche Temperatur. Meist ist ein Temperaturfühler lose oder kaputt.',
        s1: 'Drucker ausschalten.',
        s2: 'Stecker und Kabel der Temperaturfühler an Düse und Bett prüfen.',
        s3: 'Danach den Drucker neu starten.',
      },
      move_out_of_range: {
        text: 'Der Druck will außerhalb des Bauraums fahren.',
        s1: 'Prüfen, ob die Druckdatei für diesen Drucker gesliced wurde.',
        s2: 'Modell kleiner machen oder in die Mitte der Platte schieben und neu slicen.',
      },
      must_home: {
        text: 'Der Drucker weiß nicht, wo der Druckkopf steht.',
        s1: 'Am Drucker die Referenzfahrt (Home) starten.',
        s2: 'Danach den Druck neu starten.',
      },
      extrude_cold: {
        text: 'Die Düse ist zu kalt zum Drucken.',
        s1: 'Düse aufheizen lassen und noch einmal versuchen.',
        s2: 'Kommt die Meldung im Druck: Heizung der Düse prüfen.',
      },
      extrude_too_long: {
        text: 'Der Drucker sollte zu viel Filament auf einmal fördern und hat das abgelehnt.',
        s1: 'Kleinere Menge laden bzw. entladen.',
        s2: 'Druckdatei neu slicen.',
      },
      probe: {
        text: 'Der Bett-Sensor hat nicht wie erwartet ausgelöst.',
        s1: 'Düse und Sensor von Filamentresten befreien.',
        s2: 'Prüfen, ob die Druckplatte richtig aufliegt.',
        s3: 'Danach die Referenzfahrt wiederholen.',
      },
      endstop: {
        text: 'Ein Endschalter löst dauerhaft aus.',
        s1: 'Prüfen, ob der Druckkopf an der Achse festhängt oder etwas im Weg ist.',
        s2: 'Kabel des Endschalters prüfen, dann den Drucker neu starten.',
      },
      driver: {
        text: 'Ein Motortreiber meldet einen Fehler.',
        s1: 'Drucker ausschalten und abkühlen lassen.',
        s2: 'Prüfen, ob sich die Achsen frei bewegen und die Motorkabel fest stecken.',
        s3: 'Danach den Drucker neu starten.',
      },
      mcu: {
        text: 'Der Drucker hat die Verbindung zu seiner Steuerplatine verloren.',
        s1: 'Drucker aus- und wieder einschalten.',
        s2: 'Kommt das öfter: Kabel im Drucker prüfen oder den Support fragen.',
      },
      filament_runout: {
        text: 'Das Filament ist zu Ende oder wird nicht erkannt.',
        s1: 'Neues Filament einlegen bzw. prüfen, ob es bis zum Sensor reicht.',
        s2: 'Danach am Drucker oder hier „Fortsetzen“ wählen.',
      },
    },
  },
};
