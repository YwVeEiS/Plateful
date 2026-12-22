// Adaptive Schichthöhe je Objekt (components/AdaptivePanel.svelte, backend/app/engine/adaptive.py).
export default {
  adaptive: {
    title: 'Schichthöhe',
    hint: 'Feine Schichten an flachen Schrägen und Rundungen, grobe an steilen Wänden. Wie „Adaptiv“ und „Glätten“ in Orca.',
    apply: 'Schichthöhe anpassen',
    quality: 'Qualität',
    speed: 'Schnell',
    slider: 'Qualität oder Geschwindigkeit',
    chart: 'Schichthöhe über die Höhe des Objekts',
    axis: 'Schichthöhe',
    summary: 'Etwa {n} Schichten statt {m}, {lo} bis {hi} mm hoch.',
    busy: 'Wird berechnet …',
    flat: 'Dieses Objekt ist zu flach für eine angepasste Schichthöhe.',
    copies:
      'Die Kopien dieses Objekts sind unterschiedlich hoch. Eine angepasste Schichthöhe passt dann nicht für alle.',
    ranges: 'Höhenbereiche mit eigener Schichthöhe behalten diese, drumherum wird angepasst.',
    shared:
      'Mehrere Objekte mit Prime-Tower: Alle bekommen dieselbe Schichthöhe, je Höhe die feinste. Sonst bricht der Slicer ab.',
    reset: 'Zurücksetzen',
  },
};
