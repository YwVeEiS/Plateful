// U1: ein Werkzeug ohne geladenes Filament wird vor dem Start geladen (Backend printing/jobs.py, lib/precheck.js).
export default {
  printers: {
    queue_loading: 'Lädt Filament in Werkzeug {label} …',
    queue_loading_n: 'Lädt Filament in Werkzeug {label} ({n} von {of}) …',
  },
  print: {
    started_loading: 'Lädt erst Filament in Werkzeug {tools}, dann startet der Druck auf {name}',
  },
  errors: {
    interrupted:
      'Der Server wurde beim Übertragen neu gestartet. Schau am Drucker nach, ob er druckt, und starte sonst neu.',
    load_failed: 'Das Filament in Werkzeug {tool} ließ sich nicht laden. Es wurde nichts gestartet.',
    load_timeout:
      'Das Laden von Werkzeug {tool} hat zu lange gedauert. Es wurde nichts gestartet. Schau am Drucker nach.',
    tool_no_filament: 'In Werkzeug {tools} steckt keine Spule. Lege sie ein, dann startet der Druck.',
    tool_autoload_off: 'Automatisches Laden ist für Werkzeug {tools} am Drucker aus. Lade es am Drucker.',
  },
  precheck: {
    autoload: 'Werkzeug {slot} ist nicht geladen.',
    autoload_why: 'Plateful lädt das Filament vor dem Start. Das dauert ein bis zwei Minuten, dann startet der Druck.',
    no_spool: 'In Werkzeug {slot} steckt keine Spule.',
    no_spool_why: 'Lege die Spule ein und schieb das Filament in den Einzug. Sonst startet der Druck nicht.',
  },
};
