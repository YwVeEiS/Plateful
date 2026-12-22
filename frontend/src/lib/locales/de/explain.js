// Erklärungen an den Einstellungen (ⓘ hinter jedem Feld in „Erweitert“ und im Profil-Editor).
// Je Orca-Schlüssel: what = Was macht es?, when = Wann ändern?, effect = Was passiert bei mehr/weniger?,
// example = ein Beispiel. Einfache Sprache, kurze Sätze, keine Fachwörter ohne Erklärung.
export default {
  explain: {
    open: 'Erklärung zu {name}',
    what: 'Was macht das?',
    when: 'Wann ändern?',
    effect: 'Was passiert dann?',
    example: 'Beispiel',
    f: {
      // Qualität
      layer_height: {
        what: 'Wie dick jede gedruckte Schicht ist. Das Modell entsteht Schicht für Schicht von unten nach oben.',
        when: 'Wenn der Druck feiner aussehen oder schneller fertig sein soll.',
        effect:
          'Dünnere Schichten: glattere Rundungen und Schrägen, aber der Druck dauert länger. Dickere Schichten: schneller, dafür sieht man die Stufen mehr.',
        example: '0,2 mm passt fast immer. 0,12 mm für Figuren, 0,28 mm für schnelle Halter.',
      },
      initial_layer_print_height: {
        what: 'Wie dick die allererste Schicht auf dem Druckbett ist.',
        when: 'Selten. Höchstens, wenn die erste Schicht schlecht hält.',
        effect:
          'Etwas dicker verzeiht ein unebenes Bett und hält besser. Zu dünn kann Lücken geben oder die Düse kratzt.',
        example: '0,2 mm ist der übliche Wert für eine 0,4-mm-Düse.',
      },
      seam_position: {
        what: 'Wo jede Runde der Außenwand anfängt und aufhört. An dieser Stelle bleibt eine kleine Naht sichtbar.',
        when: 'Wenn die Naht auf einer Sichtseite stört.',
        effect:
          '„Ausgerichtet“ und „Hinten“ legen die Naht in eine Linie, oft an eine Kante. „Zufällig“ verteilt kleine Punkte über die ganze Fläche.',
        example: 'Bei einer Vase „Hinten“ wählen und die schöne Seite nach vorn drehen.',
      },
      ironing_type: {
        what: 'Bügeln: Die Düse fährt nach der obersten Schicht noch einmal heiß darüber und glättet sie mit ganz wenig Material.',
        when: 'Wenn flache Oberseiten ganz glatt werden sollen, z. B. bei Schildern oder Deckeln.',
        effect:
          'Glattere, fast glänzende Oberseiten. Der Druck dauert dafür spürbar länger. Bei runden Oberseiten bringt es wenig.',
        example: '„Nur ganz oben“ für ein Namensschild mit flacher Oberseite.',
      },
      wall_generator: {
        what: 'Wie die Wände berechnet werden. „Arachne“ passt die Linienbreite an, „Klassisch“ druckt immer gleich breite Linien.',
        when: 'Selten. Arachne ist bei feinen Details und Schrift meist besser.',
        effect:
          'Arachne füllt schmale Stellen sauberer und lässt weniger Lücken. Klassisch ist bei einfachen, eckigen Teilen manchmal etwas gleichmäßiger.',
        example: 'Erhabene Schrift mit dünnen Strichen: Arachne.',
      },
      fuzzy_skin: {
        what: 'Raue Oberfläche: Die Düse zittert an der Außenwand leicht hin und her. Die Seiten wirken dann matt und griffig.',
        when: 'Für Griffe oder um Schichtlinien zu verstecken.',
        effect: 'Rau und griffig statt glatt. Maße werden etwas ungenauer, der Druck dauert etwas länger.',
        example: 'Ein Werkzeuggriff, der nicht aus der Hand rutschen soll.',
      },
      elefant_foot_compensation: {
        what: 'Die erste Schicht wird etwas breiter gedrückt als der Rest. Das nennt man Elefantenfuß. Dieser Wert macht sie dafür etwas kleiner.',
        when: 'Wenn Teile unten einen kleinen Wulst haben und nicht zusammenpassen.',
        effect: 'Mehr: der untere Rand wird schmaler. Zu viel: unten entsteht eine kleine Kerbe.',
        example: '0,1 bis 0,15 mm reicht meistens.',
      },
      xy_hole_compensation: {
        what: 'Macht Löcher im Modell etwas größer (oder mit Minus kleiner), je Seite. Gedruckte Löcher fallen sonst meist etwas zu eng aus.',
        when: 'Wenn Stifte, Schrauben oder Teile nicht in die Löcher passen. Den passenden Wert zeigt der Passungstest unter Kalibrieren.',
        effect: 'Mehr: Löcher werden weiter, Teile sitzen lockerer. Zu viel: sie wackeln.',
        example: '0,1 bis 0,2 mm, wenn ein Teil ohne Spiel konstruiert ist.',
      },
      // Wände und Füllung
      wall_loops: {
        what: 'Wie viele Linien nebeneinander die Außenwand bilden.',
        when: 'Wenn ein Teil stabiler sein soll. Wände bringen mehr Festigkeit als mehr Füllung.',
        effect:
          'Mehr Wände: deutlich stabiler, braucht mehr Material und Zeit. Weniger: leichter und schneller, aber zerbrechlicher.',
        example: '2–3 Wände reichen für Deko, 4–5 für Halter und Teile mit Schrauben.',
      },
      top_shell_layers: {
        what: 'Wie viele geschlossene Schichten die Oberseite bilden.',
        when: 'Wenn man auf der Oberseite Löcher oder das Füllmuster durchscheinen sieht.',
        effect:
          'Mehr: geschlossene, glatte Oberseite. Weniger: spart Material, aber die Oberseite kann löchrig werden.',
        example: 'Bei wenig Füllung (10 %) lieber 5 statt 3 Deckschichten.',
      },
      bottom_shell_layers: {
        what: 'Wie viele geschlossene Schichten den Boden bilden.',
        when: 'Wenn der Boden stabiler oder dichter sein soll.',
        effect: 'Mehr: fester, dichter Boden. Weniger: spart etwas Material.',
        example: 'Für einen Blumentopf mehr Bodenschichten, damit er dicht bleibt.',
      },
      sparse_infill_density: {
        what: 'Wie voll das Innere des Modells gedruckt wird. 0 % ist hohl, 100 % ist ganz voll.',
        when: 'Wenn das Teil Last tragen soll oder Material und Zeit gespart werden sollen.',
        effect: 'Mehr: fester und schwerer, braucht mehr Zeit und Filament. Weniger: leichter und schneller.',
        example: '10–15 % für Deko, 20–30 % für Gebrauchsteile, 40 % und mehr nur für stark belastete Teile.',
      },
      sparse_infill_pattern: {
        what: 'Die Form des Gitters im Inneren.',
        when: 'Selten. Meist passt die Vorgabe.',
        effect:
          'Gyroid und Kubisch halten aus allen Richtungen gut. Gitter und Linien sind schnell. Blitz stützt nur die Oberseite und ist am schnellsten, aber kaum belastbar.',
        example: 'Gyroid für einen Halter, Blitz für eine Figur.',
      },
      top_surface_pattern: {
        what: 'In welchem Muster die oberste Schicht gefüllt wird.',
        when: 'Wenn die Oberseite eine Sichtfläche ist.',
        effect:
          'Monoton gibt eine gleichmäßige Oberfläche ohne Streifen. Konzentrisch folgt der Form, z. B. Kreisen. Die anderen Muster sind eher Geschmackssache.',
        example: 'Eine runde Untersetzer-Oberseite: Konzentrisch.',
      },
      only_one_wall_top: {
        what: 'Auf der obersten Schicht wird nur eine Wand gedruckt statt aller Wände.',
        when: 'Wenn die Oberseite schöner aussehen soll, vor allem mit Schrift oder Mustern.',
        effect:
          'Mehr Platz für das Oberflächenmuster, dadurch meist schönere Oberseiten. Auf die Festigkeit hat es kaum Einfluss.',
        example: 'Bei einem Deckel mit Logo einschalten.',
      },
      detect_thin_wall: {
        what: 'Druckt auch Wände, die schmaler als zwei Linien sind, statt sie wegzulassen.',
        when: 'Wenn dünne Stellen im Druck fehlen.',
        effect:
          'Feine Teile bleiben erhalten. Kann bei manchen Modellen kleine Unregelmäßigkeiten geben. Mit Arachne meist nicht nötig.',
        example: 'Dünne Flossen an einer Figur fehlen: einschalten.',
      },
      // Geschwindigkeit
      outer_wall_speed: {
        what: 'Wie schnell die sichtbare Außenwand gedruckt wird.',
        when: 'Wenn die Seiten unsauber aussehen oder der Druck schneller fertig sein soll.',
        effect: 'Langsamer: sauberere Seiten. Schneller: kürzere Druckzeit, aber eher Rillen oder Wellen.',
        example: 'Für ein Geschenk die Außenwand etwas langsamer drucken.',
      },
      inner_wall_speed: {
        what: 'Wie schnell die inneren Wände gedruckt werden. Man sieht sie später nicht.',
        when: 'Selten. Die Vorgabe des Druckers passt meist.',
        effect:
          'Schneller spart Zeit. Zu schnell kann die Wände schwächer machen, wenn das Filament nicht schnell genug schmilzt.',
        example: 'Meist die Vorgabe lassen.',
      },
      sparse_infill_speed: {
        what: 'Wie schnell die Füllung im Inneren gedruckt wird.',
        when: 'Selten. Die Vorgabe des Druckers passt meist.',
        effect: 'Schneller spart Zeit. Zu schnell schmilzt das Filament nicht genug, dann wird die Füllung schwach.',
        example: 'Meist die Vorgabe lassen.',
      },
      top_surface_speed: {
        what: 'Wie schnell die oberste, sichtbare Schicht gedruckt wird.',
        when: 'Wenn die Oberseite Streifen hat oder rau aussieht.',
        effect: 'Langsamer: glattere Oberseite. Schneller: kürzere Druckzeit.',
        example: 'Für ein Schild die Oberseite langsamer drucken.',
      },
      initial_layer_speed: {
        what: 'Wie schnell die erste Schicht gedruckt wird.',
        when: 'Wenn die erste Schicht nicht gut auf dem Bett hält.',
        effect: 'Langsamer: hält besser auf dem Bett. Schneller: spart nur wenige Sekunden.',
        example: 'Bei kleinen Teilen, die sich lösen, langsamer drucken.',
      },
      // Stützen und Haftung
      support_type: {
        what: 'Wie die Stützen unter Überhängen aussehen. Stützen bricht man nach dem Druck ab.',
        when: 'Wenn Stützen schwer abgehen oder zu viel Material brauchen.',
        effect:
          'Baum: wächst wie Äste zu den Überhängen, braucht weniger Material und geht leichter ab. Normal: gerade Stützen, gut für große flache Überhänge. „Nur gemalt“: nur dort, wo du Stützen markiert hast.',
        example: 'Eine Figur mit ausgestreckten Armen: Baum.',
      },
      support_threshold_angle: {
        what: 'Ab welcher Neigung ein Überhang Stützen bekommt. Gemessen wird von der Waagerechten aus.',
        when: 'Wenn zu viele oder zu wenige Stellen Stützen bekommen.',
        effect:
          'Größerer Winkel: mehr Stellen bekommen Stützen. Kleinerer: weniger Stützen, flache Überhänge können dann durchhängen.',
        example: '30° ist üblich. Bei gut gekühltem PLA gehen oft auch 25°.',
      },
      support_top_z_distance: {
        what: 'Der Abstand zwischen Stütze und Modell nach oben.',
        when: 'Wenn Stützen schwer abgehen oder die Unterseite unschön wird.',
        effect:
          'Größer: Stützen gehen leichter ab, die Unterseite wird rauer. Kleiner: schönere Unterseite, aber die Stütze klebt fester.',
        example: '0,2 mm bei PLA ist ein guter Start.',
      },
      brim_width: {
        what: 'Ein flacher Rand rund um das Modell auf der ersten Schicht. Er gibt mehr Halt auf dem Bett.',
        when: 'Wenn das Teil sich an den Ecken hebt oder klein und hoch ist.',
        effect: 'Breiter: hält besser, du musst danach mehr wegschneiden. 0: kein Rand.',
        example: '5 mm für einen hohen, schmalen Turm oder für ABS und ASA.',
      },
      skirt_loops: {
        what: 'Eine Linie mit etwas Abstand rund um das Modell. Sie berührt es nicht und dient nur dazu, dass das Filament gleichmäßig fließt, bevor das Modell beginnt.',
        when: 'Selten. Die meisten Drucker reinigen die Düse vorher schon selbst.',
        effect: 'Mehr Runden: Filament fließt sicherer, kostet etwas Zeit. 0: keine Schürze.',
        example: '1 Runde reicht, wenn du sehen willst, ob die erste Schicht gut läuft.',
      },
      // Filament
      nozzle_temperature: {
        what: 'Wie heiß die Düse ist, nachdem die erste Schicht fertig ist.',
        when: 'Wenn Schichten schlecht aneinander halten, Fäden ziehen oder der Druck glänzt, wo er matt sein soll.',
        effect:
          'Heißer: Schichten halten besser, aber mehr Fäden und Tropfen. Kälter: weniger Fäden, aber Teile werden spröder.',
        example: 'PLA meist 200–220 °C, PETG 230–250 °C. Werte auf der Spule beachten.',
      },
      nozzle_temperature_initial_layer: {
        what: 'Wie heiß die Düse bei der ersten Schicht ist.',
        when: 'Wenn die erste Schicht nicht gut hält.',
        effect: 'Etwas heißer hilft beim Haften. Zu heiß gibt einen breiten, unsauberen ersten Rand.',
        example: 'Oft 5 °C mehr als die normale Düsentemperatur.',
      },
      bed_temperature: {
        what: 'Wie warm das Druckbett ist. Ein warmes Bett hält das Teil fest.',
        when: 'Wenn sich das Teil löst oder die Ecken hochkommen.',
        effect: 'Wärmer: hält besser. Zu warm bei PLA: der Boden wird weich und verformt sich.',
        example: 'PLA etwa 55–65 °C, PETG 70–80 °C, ABS und ASA 90–100 °C.',
      },
      fan_max_speed: {
        what: 'Wie stark der Lüfter das frisch gedruckte Material höchstens kühlt.',
        when: 'Bei Überhängen, die durchhängen, oder bei Teilen, die sich verziehen.',
        effect:
          'Mehr Kühlung: schönere Überhänge und Brücken. Weniger: Schichten halten besser, Teile verziehen sich weniger.',
        example: 'PLA 100 %, PETG etwa 50 %, ABS und ASA wenig oder gar nicht.',
      },
      fan_min_speed: {
        what: 'Wie stark der Lüfter mindestens kühlt, sobald er läuft.',
        when: 'Selten. Wenn auch große, schnelle Schichten mehr Kühlung brauchen.',
        effect: 'Mehr: mehr Kühlung bei allen Schichten. Weniger: bessere Haftung zwischen den Schichten.',
        example: 'PLA meist 100 %, PETG eher 20–40 %.',
      },
      filament_flow_ratio: {
        what: 'Wie viel Filament gefördert wird, verglichen mit der Berechnung. 1,0 heißt genau wie berechnet.',
        when: 'Wenn Oberseiten Lücken haben oder zu dick und wulstig werden. Am besten mit der Fluss-Kalibrierung bestimmen.',
        effect:
          'Mehr: dichtere Flächen, bei zu viel werden sie wulstig. Weniger: feinere Flächen, bei zu wenig entstehen Lücken.',
        example: 'Typisch 0,95–1,0. Kleine Schritte von 0,01–0,02 ändern.',
      },
      filament_retraction_length: {
        what: 'Wie weit das Filament zurückgezogen wird, wenn die Düse über eine Lücke fährt. So tropft weniger heraus.',
        when: 'Wenn zwischen Teilen feine Fäden hängen. Am besten mit einer Kalibrierung bestimmen.',
        effect: 'Mehr: weniger Fäden. Zu viel: Lücken nach dem Fahrweg, im schlimmsten Fall verstopft die Düse.',
        example: 'Drucker mit Direktantrieb meist 0,5–1 mm.',
      },
      filament_max_volumetric_speed: {
        what: 'Wie viel Filament die Düse pro Sekunde höchstens schmelzen kann. Beim Slicen wird der Druck gebremst, damit diese Grenze nicht überschritten wird.',
        when: 'Bei neuem Filament oder wenn Wände bei schnellem Druck schwach werden. Am besten mit einer Kalibrierung bestimmen.',
        effect:
          'Höher: schnellerer Druck, aber bei zu hohem Wert schmilzt das Filament nicht ganz und die Teile werden schwach. Niedriger: sicher, aber langsamer.',
        example: 'Normales PLA etwa 15–20 mm³/s, schnelles PLA deutlich mehr.',
      },
      enable_pressure_advance: {
        what: 'Schaltet Pressure Advance ein. Der Drucker gleicht damit aus, dass das Filament beim Beschleunigen und Bremsen etwas nachläuft.',
        when: 'Wenn du einen eigenen Wert aus einer Kalibrierung eintragen willst.',
        effect: 'An: dein Wert unten gilt. Aus: der Drucker nimmt seinen eigenen Wert.',
        example: 'Nach der Pressure-Advance-Kalibrierung einschalten.',
      },
      pressure_advance: {
        what: 'Wie stark der Drucker das Nachlaufen des Filaments ausgleicht.',
        when: 'Wenn Ecken dicke Beulen oder Lücken haben. Den Wert am besten mit der Kalibrierung bestimmen.',
        effect: 'Mehr: Ecken werden schärfer, zu viel gibt Lücken. Weniger: Ecken werden runder und dicker.',
        example: 'PLA oft zwischen 0,02 und 0,06.',
      },
      // Bett-Temperaturen je Platte (Profil-Editor)
      textured_plate_temp: {
        what: 'Die Betttemperatur auf einer texturierten Platte (raue PEI-Oberfläche).',
        when: 'Wenn Teile sich auf dieser Platte lösen oder schwer abgehen.',
        effect: 'Wärmer: hält besser. Zu warm: der Boden wird weich oder Teile kleben zu fest.',
        example: 'PLA etwa 55–65 °C.',
      },
      hot_plate_temp: {
        what: 'Die Betttemperatur auf einer glatten PEI-Platte (High Temp Plate).',
        when: 'Wenn Teile sich auf dieser Platte lösen oder schwer abgehen.',
        effect: 'Wärmer: hält besser. Zu warm: der Boden wird weich oder Teile kleben zu fest.',
        example: 'PLA etwa 55–65 °C. PETG klebt auf glattem PEI sehr stark, dann Kleber als Trennschicht nehmen.',
      },
      cool_plate_temp: {
        what: 'Die Betttemperatur auf einer Cool Plate. Sie hält PLA schon bei niedriger Temperatur.',
        when: 'Wenn Teile sich auf dieser Platte lösen oder schwer abgehen.',
        effect: 'Wärmer: hält besser. Zu warm: der Boden wird weich.',
        example: 'PLA etwa 35–45 °C.',
      },
      eng_plate_temp: {
        what: 'Die Betttemperatur auf einer Engineering Plate. Sie ist für technische Filamente wie PETG, ABS oder Nylon gedacht.',
        when: 'Wenn Teile sich auf dieser Platte lösen oder schwer abgehen.',
        effect: 'Wärmer: hält besser. Zu warm: der Boden wird weich.',
        example: 'PETG etwa 70–80 °C, ABS etwa 90–100 °C.',
      },
      supertack_plate_temp: {
        what: 'Die Betttemperatur auf einer SuperTack-Platte. Sie hält Teile besonders fest.',
        when: 'Wenn Teile sich auf dieser Platte lösen oder schwer abgehen.',
        effect: 'Wärmer: hält noch besser. Meist reicht hier schon wenig Wärme.',
        example: 'PLA etwa 35–45 °C.',
      },
      filament_density: {
        what: 'Wie schwer das Filament pro Kubikzentimeter ist. Plateful rechnet damit das Gewicht des Drucks aus.',
        when: 'Nur wenn das Gewicht in der Vorschau nicht stimmt. Der Wert steht oft im Datenblatt.',
        effect: 'Ändert nur die Angabe von Gewicht und Kosten, nicht den Druck selbst.',
        example: 'PLA etwa 1,24, PETG etwa 1,27 g/cm³.',
      },
      filament_cost: {
        what: 'Was ein Kilogramm dieses Filaments kostet. Plateful rechnet damit die Kosten eines Drucks aus.',
        when: 'Wenn du sehen willst, was ein Druck kostet.',
        effect: 'Ändert nur die Kostenangabe, nicht den Druck selbst.',
        example: 'Eine 1-kg-Spule für 20 €: 20 eintragen.',
      },
      filament_retraction_speed: {
        what: 'Wie schnell das Filament beim Rückzug zurückgezogen wird.',
        when: 'Wenn trotz passender Rückzugslänge Fäden ziehen oder an den Nähten Lücken sind. Den Wert findet der Test Rückzugsgeschwindigkeit.',
        effect: 'Schneller: weniger Fäden. Zu schnell: das Filament kann im Extruder abschaben.',
        example: 'Direktextruder meist 30 bis 40 mm/s.',
      },
      filament_shrink: {
        what: 'Manche Materialien schrumpfen beim Abkühlen. Dieser Wert sagt, wie groß ein Teil danach noch ist. Plateful druckt es dafür etwas größer.',
        when: 'Bei ASA, ABS, PA und PC, wenn Maße genau stimmen müssen. Den Wert misst der Schrumpfungstest unter Kalibrieren.',
        effect: 'Kleiner: das Teil wird etwas größer gedruckt. 100 % heißt: kein Ausgleich.',
        example: 'ABS oft 99,3 bis 99,6 %, PLA 100 %.',
      },
      filament_shrinkage_compensation_z: {
        what: 'Wie der Schrumpfausgleich XY, aber für die Höhe des Teils.',
        when: 'Nur wenn auch die Höhe genau stimmen muss. Der Schrumpfungstest misst sie mit.',
        effect: 'Kleiner: das Teil wird etwas höher gedruckt. 100 % heißt: kein Ausgleich.',
        example: 'Meist 100 %, bei ABS manchmal 99,5 %.',
      },
      // Sonstiges
      enable_prime_tower: {
        what: 'Ein kleiner Turm neben dem Modell. Bei jedem Farbwechsel druckt der Drucker dort zuerst etwas, bis die neue Farbe sauber kommt.',
        when: 'Bei mehrfarbigen Drucken. Bei einer Farbe braucht man ihn nicht.',
        effect:
          'An: saubere Farbwechsel, kostet etwas Material und Platz auf dem Bett. Aus: Farben können sich am Anfang vermischen.',
        example: 'Ein zweifarbiges Schild: an lassen.',
      },
      enable_arc_fitting: {
        what: 'Rundungen werden als echte Bögen an den Drucker geschickt statt als viele kurze Geraden.',
        when: 'Selten. Die meisten Drucker brauchen das nicht.',
        effect: 'Kleinere Druckdateien. Bei manchen Druckern gibt es damit kleine Ungenauigkeiten, dann aus lassen.',
        example: 'Meist aus lassen.',
      },
      print_sequence: {
        what: 'Bei mehreren Teilen auf dem Bett: alle Teile Schicht für Schicht gleichzeitig, oder ein Teil nach dem anderen ganz fertig.',
        when: 'Wenn viele kleine Teile auf dem Bett liegen und ein Fehler nicht alle verderben soll.',
        effect:
          'Objekt für Objekt: weniger Fahrwege, ein Fehler trifft nur ein Teil. Geht aber nur mit niedrigen Teilen, weil der Druckkopf sonst an fertigen Teilen hängen bleibt.',
        example: 'Zehn flache Anhänger: Objekt für Objekt.',
      },
    },
  },
};
