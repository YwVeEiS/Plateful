// The connection behind the live channel (live.svelte.js), without Svelte so it can be tested.
// Reconnects with a growing pause when the socket closes. A socket can also hang half open: after a Wi-Fi drop
// or a network change the browser often never reports a close, the page then waits forever for messages that
// can't arrive. So the client pings every PING_EVERY (the server answers "pong", and sends a heartbeat by itself
// every 25 s); if nothing at all came for DEAD_AFTER, the socket counts as dead and a new one is opened. The same
// holds for a socket that never opens.

export const PING_EVERY = 15000;
export const DEAD_AFTER = 35000;
const MAX_DELAY = 15000;

/**
 * @param {{ url: () => string, onOpen?: () => void, onMessage?: (data: any) => void, onDown?: () => void,
 *           WebSocketImpl?: any }} opts
 */
export function createLiveConnection({
  url,
  onOpen = () => {},
  onMessage = () => {},
  onDown = () => {},
  WebSocketImpl,
}) {
  let sock = null;
  let wanted = false;
  let retry = 0;
  let retryTimer = null;
  let pingTimer = null;
  let lastSeen = 0;

  function connect() {
    wanted = true;
    if (sock) return;
    clearTimeout(retryTimer);
    retryTimer = null;
    const WS = WebSocketImpl ?? globalThis.WebSocket;
    const s = new WS(url());
    sock = s;
    lastSeen = Date.now();
    clearInterval(pingTimer);
    pingTimer = setInterval(check, PING_EVERY);
    s.onopen = () => {
      if (s !== sock) return;
      retry = 0;
      lastSeen = Date.now();
      onOpen();
    };
    s.onmessage = (ev) => {
      if (s !== sock) return;
      lastSeen = Date.now();
      if (ev.data === 'pong') return;
      onMessage(ev.data);
    };
    s.onclose = (ev) => {
      if (s === sock) down(ev?.code);
    };
  }

  /** Every PING_EVERY: silent for too long → dead, else ping (only once the socket is open). */
  function check() {
    if (!sock) return;
    if (Date.now() - lastSeen > DEAD_AFTER) {
      drop();
      return;
    }
    if (sock.readyState === 1) {
      try {
        sock.send('ping');
      } catch {
        /* the next check notices */
      }
    }
  }

  /** Give up the current socket without waiting for the browser's close event (which may never come). */
  function drop() {
    const s = sock;
    if (!s) return;
    s.onopen = s.onmessage = s.onclose = null;
    try {
      s.close();
    } catch {
      /* already closed */
    }
    down(null);
  }

  function down(code) {
    sock = null;
    clearInterval(pingTimer);
    pingTimer = null;
    onDown();
    if (!wanted || code === 4401) return; // signed out
    const delay = Math.min(1000 * 2 ** retry, MAX_DELAY);
    retry += 1;
    clearTimeout(retryTimer);
    retryTimer = setTimeout(connect, delay);
  }

  /** Back in the foreground: connect right away if there is no socket (instead of waiting for the timer). */
  function resume() {
    if (!wanted || sock) return;
    retry = 0;
    connect();
  }

  /** Network is back (window "online"): the old socket most likely died with the old network, open a new one now. */
  function renew() {
    if (!wanted) return;
    if (sock) drop();
    retry = 0;
    connect();
  }

  function disconnect() {
    wanted = false;
    clearTimeout(retryTimer);
    retryTimer = null;
    const s = sock;
    if (s) {
      s.onopen = s.onmessage = s.onclose = null;
      sock = null;
      clearInterval(pingTimer);
      pingTimer = null;
      try {
        s.close();
      } catch {
        /* already closed */
      }
    }
  }

  return {
    connect,
    disconnect,
    resume,
    renew,
    get socket() {
      return sock;
    },
  };
}
