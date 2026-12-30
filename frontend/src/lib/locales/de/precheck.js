// Vor-dem-Druck-Check (lib/precheck.js, components/PreCheck.svelte).
export default {
  precheck: {
    title: 'Vor dem Druck',
    count_one: '1 Hinweis',
    count: '{n} Hinweise',
    hide: 'Nicht mehr zeigen',
    hidden_one: '1 Hinweis ausgeblendet',
    hidden: '{n} Hinweise ausgeblendet',
    show_all: 'Wieder zeigen',
    hidden_toast: 'Ausgeblendet. Unter Mehr › Hilfen & Hinweise kannst du es wieder zeigen.',
    settings_header: 'Hinweise nach dem Slicen',
    settings_on: 'Hinweise vor dem Druck zeigen',
    settings_footer:
      'Tipps zu Druckplatte, Material, Stützen und Co. Echte Probleme wie eine zu weiche Düse siehst du immer. Gilt für dein Konto auf allen Geräten.',
    settings_show_hidden: 'Ausgeblendete wieder zeigen',
    settings_shown: 'Alle Hinweise werden wieder gezeigt',
    applied: 'Übernommen',
    fix_plate: '{plate} nehmen',
    fix_tool: 'Externe Spule nehmen',
    fix_supports: 'Stützen an',
    fix_brim: 'Brim an',
    nozzle: 'Die Düse ist zu weich für Filament mit Fasern.',
    nozzle_why:
      'Kohle- oder Glasfasern schleifen eine Messingdüse in wenigen Stunden aus. Setze eine gehärtete Düse ein oder stelle den Düsentyp in den Druckereinstellungen um. Bis dahin hält Plateful den Druck an.',
    bed: '{mat} passt nicht gut zu {plate}.',
    bed_why_stick:
      'Auf glattem PEI schweißt sich das Material fest und kann beim Ablösen die Oberfläche herausreißen. Wenn du glatt willst: vorher dünn Klebestift als Trennschicht auftragen.',
    bed_why_cold:
      'Cool Plate und SuperTack sind für niedrige Betttemperaturen gebaut und werden für dieses Material nicht heiß genug. Das Teil löst sich unterwegs oder verzieht sich. Plateful heizt die Platte nur so weit, wie sie dafür gebaut ist.',
    bed_why_profile:
      'Das Filamentprofil markiert diese Platte als ungeeignet. Plateful heizt das Bett auf die übliche Temperatur des Filaments. Nimm Klebestift oder eine andere Platte.',
    bed_tip:
      'Texturiert ist der sichere Standard. Glatt gibt eine glänzende Unterseite, Schimmer eine Effekt-Unterseite.',
    ams: '{mat} in {slot}: weiches Filament hängt leicht im AMS.',
    ams_why:
      'Biegsames Filament knickt in den langen Wegen des AMS und blockiert. Über die externe Spule läuft es direkt zum Druckkopf.',
    enclosure: '{mat} braucht ein Gehäuse, dieser Drucker ist offen.',
    enclosure_why:
      'Das Material schrumpft beim Abkühlen stark. Im Luftzug löst es sich vom Bett oder reißt zwischen den Schichten. Fenster zu, Brim an, und am besten eine Haube oder einen Karton über den Drucker.',
    damp: 'Das AMS mit {slot} ist feucht, {mat} zieht Wasser.',
    damp_why:
      'Feuchtes Filament knistert, zieht Fäden und wird spröde. Vorher trocknen (etwa {temp} °C, {hours} h) und das Trockenmittel im AMS tauschen.',
    supports: 'Das Modell hat Überhänge, Stützen sind aus.',
    supports_why: 'Überhänge, die flacher als etwa 45° sind, hängen ohne Stützen durch oder fallen ab.',
    brim: 'Wenig Auflagefläche und kein Brim.',
    brim_tall: 'Hoch und schmal, und kein Brim.',
    brim_why:
      'Ein Brim ist ein dünner Rand um das Teil. Er gibt mehr Halt, damit es nicht umkippt oder sich löst, und lässt sich danach abbrechen.',
    tall: 'Hoch und schmal: Das Teil kann wackeln.',
    tall_why:
      'Je höher es wird, desto mehr schwingt es mit. Langsamer drucken oder, wenn es geht, liegend drucken. Ein Brim ist schon an.',
    orca_bed_hot: 'Das Bett ist heißer, als das Filament verträgt.',
    orca_bed_hot_why:
      'Im geschlossenen Drucker staut sich die Wärme, das Filament wird schon im Zulauf weich und verstopft die Düse. Tür öffnen bzw. Deckel abnehmen.',
    orca_timelapse: 'Der Zeitraffer passt nicht zu diesem Druck.',
    orca_timelapse_why:
      'Bei Druck Objekt für Objekt kann der Drucker keinen normalen Zeitraffer machen. Den Zeitraffer ausschalten oder alles gemeinsam drucken.',
    orca_floating: 'Es gibt Teile, die in der Luft schweben.',
    orca_floating_why:
      'Diese Stellen haben nichts unter sich und werden ins Leere gedruckt. Stützen einschalten oder das Modell anders hinlegen.',
    orca_empty: 'Das Modell hat leere Schichten.',
    orca_empty_why:
      'Zwischen zwei Teilen fehlt Material, der obere Teil hätte keinen Halt. Prüfe, ob das Modell richtig auf dem Bett liegt.',
    orca_thin: 'Manche Wände sind sehr dünn.',
    orca_thin_why: 'Wände, die dünner als eine Linie der Düse sind, werden lückenhaft oder fehlen ganz.',
    shared_slot:
      'Verschiedene Farben teilen sich einen Slot ({slots}). Sie kommen alle in der Farbe der eingelegten Spule.',
    shared_slot_why:
      'Die Spule wird während des Drucks nicht getauscht. Schalte „Während des Drucks wechseln“ ein, wenn der Drucker das kann, oder ordne die Farben anderen Slots zu.',
    profile_none: 'Kein Profil für {mat} auf diesem Drucker: mit dem PLA-Profil ({profile}) gesliced.',
    profile_none_why:
      'Temperaturen und Geschwindigkeiten von PLA passen fast nie zu {mat}. Wähle vor dem Druck ein Filamentprofil für den Slot (Slot beim Drucker antippen).',
    profile_family: 'Kein eigenes Profil für {mat}: mit {profile} gesliced.',
    profile_family_why:
      'Der Drucker hat kein Profil für dieses Material, Plateful hat das nächstverwandte genommen. Klappt der Druck nicht gut, wähle für den Slot ein anderes Filamentprofil.',
    orca_other: 'Orca meldet: {msg}',
    orca_other_why: 'Eine Warnung des Slicers. Sie hält den Druck nicht auf.',
  },
};
