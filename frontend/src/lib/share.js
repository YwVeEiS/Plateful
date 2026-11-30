// Geteilter Link (Web-Share-Ziel im Manifest): /?url=…&text=… → #/print?link=…
// Eigenes Modul, das main.js zuerst importiert: Importe laufen vor dem übrigen Code, der Router liest die Adresse
// schon beim Laden.
const q = new URLSearchParams(location.search);
const shared = q.get('url') || q.get('text') || '';
if (shared) history.replaceState(null, '', `${location.pathname}#/print?link=${encodeURIComponent(shared)}`);
