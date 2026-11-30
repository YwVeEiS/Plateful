// Android-App: ersetzt die Tauri-Aufrufe der Startseite (apps/tauri/src/connect.js) durch Nachrichten an die App
// (MainActivity.java). Die App schickt einen Nachrichtenkanal nur an diese eingebaute Seite
// (https://appassets.androidplatform.net), eine Seite vom Server bekommt ihn nicht.
(() => {
  let port = null;
  let ready;
  const portReady = new Promise((r) => (ready = r));
  const waiting = new Map();
  let next = 1;
  window.addEventListener('message', (e) => {
    if (port || e.data !== 'plateful-bridge' || !e.ports || !e.ports[0]) return;
    port = e.ports[0];
    port.onmessage = (m) => {
      const d = JSON.parse(m.data);
      const w = waiting.get(d.id);
      if (!w) return;
      waiting.delete(d.id);
      if (d.ok) w.resolve(d.value);
      else w.reject(d.error);
    };
    ready();
  });
  async function invoke(cmd, args) {
    await portReady;
    return new Promise((resolve, reject) => {
      const id = next++;
      waiting.set(id, { resolve, reject });
      port.postMessage(JSON.stringify({ id, cmd, args: args || {} }));
    });
  }
  window.__TAURI__ = { core: { invoke } };
  window.platefulDevice = 'android';
})();
