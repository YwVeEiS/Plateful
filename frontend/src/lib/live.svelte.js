// Live channel to the backend (WebSocket /ws).
// If the server reports a different version than this app, it reloads once (new version installed).
// If the connection drops (e.g. because the backend reloads) or hangs (Wi-Fi gone), it reconnects (liveconn.js);
// the hello after reconnecting makes the stores load fresh (printers.svelte.js).
import { appVersion } from './session.svelte.js';
import { createLiveConnection } from './liveconn.js';

export const live = $state({ connected: false, everConnected: false, offlineSince: null, updating: false });

const listeners = new Set();
const conn = createLiveConnection({
  url: () => `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/ws`,
  onOpen() {
    live.connected = true;
    live.everConnected = true;
    live.offlineSince = null;
  },
  onMessage(data) {
    let msg;
    try {
      msg = JSON.parse(data);
    } catch {
      return;
    }
    if (msg.type === 'hello') checkVersion(msg.version);
    for (const fn of listeners) fn(msg);
  },
  onDown() {
    live.connected = false;
    live.offlineSince ??= Date.now();
  },
});

export function onLive(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function connectLive() {
  conn.connect();
}

export function disconnectLive() {
  conn.disconnect();
  live.connected = false;
}

function checkVersion(serverVersion) {
  if (!serverVersion || appVersion === 'dev' || serverVersion === 'dev' || serverVersion === appVersion) return;
  // reload only once per version, in case the server still serves the old web app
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

// app comes back from the background: reconnect right away instead of waiting for the timer
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') conn.resume();
});
// network is back (Wi-Fi again, other network): the old socket rarely notices by itself
window.addEventListener('online', () => conn.renew());
