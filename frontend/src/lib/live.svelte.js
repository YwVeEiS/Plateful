// Live-Kanal zum Backend (WebSocket /ws).
// Meldet der Server eine andere Version als diese App, lädt sie sich einmal neu (neue Version eingespielt).
// Bricht die Verbindung ab (z. B. weil das Backend neu lädt), wird mit wachsender Pause neu verbunden.
import { appVersion } from './session.svelte.js';

export const live = $state({ connected: false, everConnected: false, offlineSince: null, updating: false });

const listeners = new Set();
let ws = null;
let retry = 0;
let timer = null;
let wanted = false;

export function onLive(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function connectLive() {
  wanted = true;
  if (ws) return;
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  ws = new WebSocket(`${proto}//${location.host}/ws`);
  ws.onopen = () => {
    retry = 0;
    live.connected = true;
    live.everConnected = true;
    live.offlineSince = null;
  };
  ws.onmessage = (ev) => {
    if (ev.data === 'pong') return;
    let msg;
    try {
      msg = JSON.parse(ev.data);
    } catch {
      return;
    }
    if (msg.type === 'hello') checkVersion(msg.version);
    for (const fn of listeners) fn(msg);
  };
  ws.onclose = (ev) => {
    ws = null;
    live.connected = false;
    live.offlineSince ??= Date.now();
    if (!wanted || ev.code === 4401) return; // abgemeldet
    const delay = Math.min(1000 * 2 ** retry, 15000);
    retry += 1;
    clearTimeout(timer);
    timer = setTimeout(connectLive, delay);
  };
}

export function disconnectLive() {
  wanted = false;
  clearTimeout(timer);
  ws?.close();
  ws = null;
  live.connected = false;
}

function checkVersion(serverVersion) {
  if (!serverVersion || appVersion === 'dev' || serverVersion === 'dev' || serverVersion === appVersion) return;
  // nur einmal je Version neu laden, falls der Server die alte WebApp ausliefert
  const key = `plateful-reloaded-${serverVersion}`;
  try {
    if (sessionStorage.getItem(key)) return;
    sessionStorage.setItem(key, '1');
  } catch {
    return;
  }
  live.updating = true;
  setTimeout(() => location.reload(), 600);
}

// App kommt aus dem Hintergrund: sofort neu verbinden statt auf den Zeitgeber zu warten
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible' && wanted && !ws) {
    clearTimeout(timer);
    retry = 0;
    connectLive();
  }
});
