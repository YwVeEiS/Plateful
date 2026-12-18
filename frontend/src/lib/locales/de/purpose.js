// Zweck-Vorlagen über den Grundeinstellungen (B8) und die Hilfe (ⓘ) zu Qualität, Stabilität, Stützen,
// Brim und Druckplatte. Hilfe je Einstellung wie in explain.js: what, when, effect, example.
export default {
  purpose: {
    title: 'Wofür ist der Druck?',
    p: {
      decor: 'Deko',
      part: 'Gebrauchsteil',
      test: 'Schnell testen',
      outdoor: 'Draußen',
    },
    sets: 'Stellt ein: {list}. Alles bleibt einzeln änderbar.',
    change: {
      quality: 'Qualität {v}',
      strength: 'Stabilität {v}',
      decor: 'Naht hinten, Oberseite gebügelt',
    },
    material: 'Für draußen besser {m}: Es hält Sonne, Regen und Wärme aus. PLA wird in der Sonne weich und blass.',
    help: {
      quality: {
        what: 'Wie fein gedruckt wird. Dahinter steckt vor allem die Schichtdicke: Fein heißt dünne Schichten.',
        when: 'Fein für Figuren und Sichtteile, Schnell für Halter und Tests, sonst Normal.',
        effect:
          'Feiner: glattere Rundungen, aber deutlich länger. Schneller: man sieht die Schichten mehr, dafür ist der Druck früher fertig.',
        example: 'Eine Figur in Fein, ein Kabelhalter in Schnell.',
      },
      strength: {
        what: 'Wie viele Wände das Teil bekommt und wie dicht es innen gefüllt ist.',
        when: 'Stabil für Teile, die etwas tragen oder halten. Leicht für Deko und Tests.',
        effect:
          'Stabiler: hält mehr aus, braucht aber mehr Filament und Zeit. Leichter: spart Material, bricht schneller.',
        example: 'Ein Regalhalter in Stabil, eine Vase in Leicht.',
      },
      supports: {
        what: 'Stützen tragen Teile, die frei in der Luft hängen. Nach dem Druck brichst du sie ab.',
        when: 'Wenn das Modell Überhänge hat, die steiler als etwa 45° sind, oder Brücken ohne Halt.',
        effect:
          '„Automatisch“ stützt nur von der Platte aus, „Überall“ auch auf dem Modell selbst. Mit Stützen wird die Unterseite rauer und es dauert länger.',
        example: 'Ein ausgestreckter Arm einer Figur braucht Stützen, ein Würfel nicht.',
      },
      adhesion: {
        what: 'Der Brim ist ein flacher Rand um die erste Schicht. Er gibt dem Teil mehr Fläche auf der Platte.',
        when: 'Bei kleinen Auflageflächen, hohen schmalen Teilen und bei ABS, ASA oder Nylon, die sich gern hochbiegen.',
        effect: 'Mit Brim hält das Teil besser und wölbt sich weniger. Danach musst du den Rand abziehen.',
        example: 'Ein hoher, schmaler Turm oder eine ASA-Box: Brim an.',
      },
      bed: {
        what: 'Welche Druckplatte gerade im Drucker liegt. Danach richtet sich die Betttemperatur.',
        when: 'Immer, wenn du die Platte wechselst. Sie muss zur Platte im Drucker passen.',
        effect:
          'Die Unterseite bekommt die Oberfläche der Platte: texturiert matt und griffig, glatt glänzend, Schimmer mit Glitzer.',
        example: 'Ein Schild mit glänzender Rückseite: glatte Platte.',
      },
    },
  },
};
