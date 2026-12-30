// Mehr Farben als Slots: Spule während des Drucks tauschen (lib/swaps.js, components/printsetup/SwapSection.svelte,
// components/SwapCard.svelte).
export default {
  swap: {
    title: 'Mehr Farben als Slots',
    switch: 'Während des Drucks wechseln',
    switch_sub: 'Farben, die nacheinander drankommen, teilen sich einen Slot.',
    foot_live:
      'Ist die alte Farbe fertig, sagt Plateful dir Bescheid. Tauschst du die Spule rechtzeitig und tippst „Getauscht“, druckt er ohne Halt weiter. Sonst wartet er an der Pause.',
    foot_pause:
      'Vor dem Wechsel pausiert der Drucker. Plateful sagt dir vorher Bescheid. Tausch das Filament am Display (entladen, neues laden), dann geht es weiter.',
    after_slice: 'Nach dem Slicen zeigt Plateful hier, wann gewechselt wird.',
    summary: '{colors} Farben, {slots} Slots: {n} Wechsel während des Drucks',
    conflicts: 'Das geht so nicht: {n}× überschneiden sich Farben im selben Slot',
    slot: 'Slot {slot}',
    tool: 'Werkzeug {slot}',
    at_layer: 'ab Schicht {layer}',
    no_stop: 'ohne Halt möglich',
    with_pause: 'mit Pause',
    load_first: '{slot}: diese Farbe vor dem Start einlegen',
    conflict_layers: '{slot}: beide auf Schicht {from}–{to}',
    conflict_order: '{slot}: beide auf derselben Schicht',
    conflict_material: '{slot}: verschiedene Materialien, nur gleiches Material kann getauscht werden',
    suggestion: 'Plateful hat eine Zuordnung ohne Überschneidung gefunden.',
    apply: 'Übernehmen',
    card_title: 'Spule tauschen',
    now_live: '{slot} jetzt gegen diese Farbe tauschen',
    coming: 'Bei Schicht {layer} pausiert der Drucker: {slot} gegen diese Farbe tauschen',
    waiting: 'Pausiert: {slot} gegen diese Farbe tauschen',
    waiting_unload: 'Pausiert: am Display entladen, {slot} gegen diese Farbe tauschen und laden',
    done_btn: 'Getauscht',
    done_toast: 'Danke, es geht weiter.',
    done_toast_later: 'Danke. An der Pause geht es gleich weiter.',
  },
  notify: {
    kind_swap: 'Spule tauschen',
  },
  errors: {
    swap_conflict: 'Farben im selben Slot überschneiden sich. Ordne sie anders zu oder schalte den Wechsel aus.',
    swap_start:
      'Ein Slot braucht vor dem Start eine andere Farbe (siehe „Mehr Farben als Slots“). Leg sie ein, prüf die Farbe am Slot und starte dann.',
    swap_failed: 'Die Pausen für den Spulenwechsel ließen sich nicht einfügen.',
    swap_in_pause: 'Dieses Werkzeug lässt sich erst in der Pause tauschen.',
    swap_not_due: 'Die alte Farbe wird noch gebraucht. Warte, bis Plateful Bescheid sagt.',
    swap_not_found: 'Diesen Wechsel gibt es nicht.',
    job_not_running: 'Der Druck läuft nicht mehr.',
  },
};
