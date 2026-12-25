// Start page of the Plateful app: enter the server address once, after that the app opens the web app directly.
// The web app remembers where it was opened from (?platefulApp=…) and offers "Change server",
// which leads back here (?change=1).
// Slicer buttons of MakerWorld, Printables and Snapmaker Space (bambustudioopen://, prusaslicer://, orcaslicer://,
// snapmaker-orca://) are passed
// here by the app (?open=<link>); the file then goes to "Open from link" in the web app.
(() => {
  const KEY = 'plateful-server';
  const de = (navigator.language || '').toLowerCase().startsWith('de');
  const T = de
    ? {
        lead: 'Mit welchem Plateful-Server soll sich die App verbinden?',
        label: 'Adresse',
        hint: 'Zum Beispiel https://plateful.example.com oder http://192.168.1.10:8320',
        go: 'Verbinden',
        checking: 'Prüfe …',
        anyway: 'Trotzdem verbinden',
        invalid: 'Das sieht nicht wie eine Adresse aus.',
        unreachable: 'Der Server antwortet nicht. Bist du im Heimnetz oder per VPN verbunden?',
        or: 'oder',
        local: 'Lokal auf diesem Rechner',
        localHint: 'Ohne Server: Plateful slict hier auf diesem Rechner mit Snapmaker Orca. Eigene Bibliothek und Drucker.',
        starting: 'Starte …',
        localFailed: 'Der lokale Modus ließ sich nicht starten',
        orcaNeeded: (v, mb) => `Zum Slicen braucht Plateful einmalig Snapmaker Orca ${v}. Es wird von GitHub geladen (${mb} MB) und auf diesem Rechner gespeichert.`,
        orcaGo: 'Laden und starten',
        orcaRetry: 'Erneut versuchen',
        orcaDownload: (a, b) => `Lade … ${a} von ${b} MB`,
        orcaVerify: 'Prüfe die Datei …',
        orcaInstall: 'Richte Orca ein …',
        orcaFailed: 'Laden fehlgeschlagen',
        orcaUnsupported: 'Für dieses System gibt es kein passendes Orca zum Laden.',
      }
    : {
        lead: 'Which Plateful server should the app connect to?',
        label: 'Address',
        hint: 'For example https://plateful.example.com or http://192.168.1.10:8320',
        go: 'Connect',
        checking: 'Checking …',
        anyway: 'Connect anyway',
        invalid: 'That doesn’t look like an address.',
        unreachable: 'The server isn’t answering. Are you on your home network or VPN?',
        or: 'or',
        local: 'Local on this computer',
        localHint: 'No server needed: Plateful slices here on this computer with Snapmaker Orca. Separate library and printers.',
        starting: 'Starting …',
        localFailed: 'Local mode could not be started',
        orcaNeeded: (v, mb) => `To slice, Plateful needs Snapmaker Orca ${v} once. It is downloaded from GitHub (${mb} MB) and kept on this computer.`,
        orcaGo: 'Download and start',
        orcaRetry: 'Try again',
        orcaDownload: (a, b) => `Downloading … ${a} of ${b} MB`,
        orcaVerify: 'Checking the file …',
        orcaInstall: 'Setting up Orca …',
        orcaFailed: 'Download failed',
        orcaUnsupported: 'There is no matching Orca download for this system.',
      };
  // Android and iOS app (apps/android/start/android.js, apps/ios/start/ios.js): "device" instead of "computer"
  if (window.platefulDevice === 'android' || window.platefulDevice === 'ios') {
    T.local = de ? 'Lokal auf diesem Gerät' : 'Local on this device';
    T.localHint = de
      ? 'Ohne Server: Plateful slict hier auf diesem Gerät mit Snapmaker Orca. Eigene Bibliothek und Drucker.'
      : 'No server needed: Plateful slices here on this device with Snapmaker Orca. Separate library and printers.';
  }
  const $ = (id) => document.getElementById(id);
  // index.html starts with only the logo when a saved server opens directly; the form comes back when it is needed
  const showForm = () => document.documentElement.classList.remove('auto');
  document.documentElement.lang = de ? 'de' : 'en';
  $('lead').textContent = T.lead;
  $('label').textContent = T.label;
  $('hint').textContent = T.hint;
  $('go').textContent = T.go;
  $('anyway').textContent = T.anyway;

  const params = new URLSearchParams(location.search);
  const saved = localStorage.getItem(KEY) || '';
  const PENDING = 'plateful-open-link';
  if (params.get('open')) {
    const file = slicerLink(params.get('open'));
    if (file) sessionStorage.setItem(PENDING, file);
  }
  // "Share" to the Android app (?share=<text with link>): goes to "Open from link", the web app finds the link
  if (params.get('share')) sessionStorage.setItem(PENDING, params.get('share').slice(0, 3000));

  // Slicer link → file address (with #name=… if the link carries a file name), otherwise null.
  //   bambustudioopen://<encoded address>&name=<file>   (MakerWorld, this is how Bambu Studio reads it)
  //   prusaslicer://open?file=<encoded address>           (Printables, OrcaSlicer the same)
  //   snapmaker-orca://open?file=<encoded address>&name=<file>   (Snapmaker Space)
  function slicerLink(raw) {
    let url = '';
    let name = '';
    const bs = /^bambustudioopen:\/\/(.+)$/i.exec(raw);
    if (bs) {
      let rest = bs[1];
      try {
        rest = decodeURIComponent(rest);
      } catch {
        /* already readable */
      }
      const i = rest.lastIndexOf('&name=');
      url = i >= 0 ? rest.slice(0, i) : rest;
      name = i >= 0 ? rest.slice(i + 6) : '';
    } else {
      const m = /[?&]file=([^&#]+)/i.exec(raw);
      if (m) {
        try {
          url = decodeURIComponent(m[1]);
        } catch {
          url = m[1];
        }
      }
      const n = /[?&]name=([^&#]+)/i.exec(raw);
      if (n) name = n[1];
    }
    if (!/^https?:\/\//i.test(url)) return null;
    try {
      name = decodeURIComponent(name);
    } catch {
      /* leave as is */
    }
    name = name.split(/[\\/]/).pop().trim();
    return name ? `${url.split('#')[0]}#name=${encodeURIComponent(name)}` : url;
  }
  $('url').value = saved === 'local' ? localStorage.getItem('plateful-last-server') || '' : saved;

  function normalize(raw) {
    let s = raw.trim().replace(/\/+$/, '');
    if (!s) return null;
    // without a scheme: IP addresses over http, names over https
    if (!/^https?:\/\//i.test(s)) s = (/^[\d.]+(:\d+)?$/.test(s) ? 'http://' : 'https://') + s;
    try {
      const u = new URL(s);
      return u.origin + u.pathname.replace(/\/+$/, '');
    } catch {
      return null;
    }
  }

  function target() {
    const file = sessionStorage.getItem(PENDING);
    sessionStorage.removeItem(PENDING);
    return file ? `#/print?link=${encodeURIComponent(file)}` : '#/';
  }

  // last used server, even if local mode is currently saved (switching from the web app)
  const LAST = 'plateful-last-server';
  if (saved && saved !== 'local' && !localStorage.getItem(LAST)) localStorage.setItem(LAST, saved);

  // Slicing on this device (switch under "More" in the web app, arrives here as ?device=1|0): the app starts
  // its built-in backend and passes port and device key to the web app (backend/app/engine/device.py).
  // The device key is derived from the start key used to sign in locally, but is not that key.
  const DEVICE = 'plateful-device-slicing';
  if (params.has('device')) localStorage.setItem(DEVICE, params.get('device') === '1' ? '1' : '0');
  const deviceWanted = () => localStorage.getItem(DEVICE) === '1';

  async function sha256hex(text) {
    const d = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
    return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, '0')).join('');
  }

  async function deviceParam() {
    if (!deviceWanted() || !(await localReady)) return '';
    try {
      const { port, key } = await invoke('local_start');
      return `&platefulDevice=${port}.${await sha256hex(`plateful-device:${key}`)}`;
    } catch {
      return ''; // then the server slices as before
    }
  }

  let afterOrca = () => openLocal();

  async function open(server) {
    localStorage.setItem(KEY, server);
    localStorage.setItem(LAST, server);
    if (deviceWanted() && (await localReady) && (await needOrca())) {
      // Orca is still missing: download it first, then go on to the server
      afterOrca = () => open(server);
      return;
    }
    const dev = await deviceParam();
    location.href = `${server}/?platefulApp=${encodeURIComponent(location.origin)}${dev}${target()}`;
  }

  // Local mode: the app starts the built-in backend (src-tauri/src/local.rs) and signs in with the key
  const LOCAL = 'local';
  const invoke = window.__TAURI__?.core?.invoke;
  $('or').textContent = T.or;
  $('localgo').textContent = T.local;
  $('localhint').textContent = T.localHint;

  const mb = (n) => Math.round(n / 1e6);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // Orca is missing: show a note with the size, download on request (src-tauri/src/orca.rs) and then start
  async function needOrca() {
    const s = await invoke('orca_status');
    if (s.installed) return false;
    showForm();
    $('orca').hidden = false;
    $('localgo').hidden = true;
    $('localhint').hidden = true;
    $('orcatext').textContent = s.can_download ? T.orcaNeeded(s.version, mb(s.size)) : T.orcaUnsupported;
    $('orcago').hidden = !s.can_download;
    $('orcago').textContent = T.orcaGo;
    return true;
  }

  async function installOrca() {
    $('localerror').textContent = '';
    $('orcago').disabled = true;
    $('orcabar').hidden = false;
    try {
      await invoke('orca_install');
      for (;;) {
        await sleep(400);
        const p = (await invoke('orca_status')).progress || {};
        if (p.state === 'download') {
          $('orcabar').max = p.total || 1;
          $('orcabar').value = p.done;
          $('orcastate').textContent = T.orcaDownload(mb(p.done), mb(p.total));
        } else if (p.state === 'verify' || p.state === 'install') {
          $('orcabar').removeAttribute('value');
          $('orcastate').textContent = p.state === 'verify' ? T.orcaVerify : T.orcaInstall;
        } else if (p.state === 'done') {
          break;
        } else if (p.state === 'error') {
          throw new Error(p.error);
        }
      }
      $('orca').hidden = true;
      $('localgo').hidden = false;
      $('localhint').hidden = false;
      return afterOrca();
    } catch (e) {
      $('orcabar').hidden = true;
      $('orcastate').textContent = '';
      $('orcago').disabled = false;
      $('orcago').textContent = T.orcaRetry;
      $('localerror').textContent = `${T.orcaFailed} (${e.message || e}).`;
    }
  }
  $('orcago').addEventListener('click', installOrca);

  async function openLocal() {
    $('localerror').textContent = '';
    if (await needOrca()) return;
    $('localgo').disabled = true;
    $('localgo').textContent = T.starting;
    try {
      const { port, key } = await invoke('local_start');
      localStorage.setItem(KEY, LOCAL);
      const q = new URLSearchParams({ key, app: location.origin, to: target() });
      location.href = `http://127.0.0.1:${port}/api/auth/local?${q}`;
    } catch (e) {
      showForm();
      $('localgo').disabled = false;
      $('localgo').textContent = T.local;
      $('localerror').textContent = `${T.localFailed} (${e}).`;
    }
  }
  $('localgo').addEventListener('click', openLocal);
  const localReady = invoke ? invoke('local_available').catch(() => false) : Promise.resolve(false);
  localReady.then((ok) => {
    $('local').hidden = !ok;
  });

  // Rough reachability check (no-cors: the answer can't be read, but a network error shows)
  async function reachable(server) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 6000);
    try {
      await fetch(`${server}/api/health`, { mode: 'no-cors', cache: 'no-store', signal: ctrl.signal });
      return true;
    } catch {
      return false;
    } finally {
      clearTimeout(timer);
    }
  }

  let pending = null;
  $('form').addEventListener('submit', async (e) => {
    e.preventDefault();
    $('error').textContent = '';
    $('anyway').hidden = true;
    const server = normalize($('url').value);
    if (!server) {
      $('error').textContent = T.invalid;
      return;
    }
    $('go').disabled = true;
    $('go').textContent = T.checking;
    const ok = await reachable(server);
    $('go').disabled = false;
    $('go').textContent = T.go;
    if (ok) return open(server);
    pending = server;
    $('error').textContent = T.unreachable;
    $('anyway').hidden = false;
  });
  $('anyway').addEventListener('click', () => pending && open(pending));

  // open the saved server directly, unless "Change server" was chosen.
  // If it doesn't answer (on the road without VPN), the app stays here instead of on an error page.
  // slicing switch from the web app (?device=…): back to the last used server
  const server = params.has('device') ? localStorage.getItem(LAST) : saved !== LOCAL && !params.has('change') ? saved : null;
  // "Without a server on this device" from the web app's sign-in page: ?switch=local
  if (params.get('switch') === 'local') {
    localReady.then((ok) => {
      if (ok) return openLocal();
      showForm();
      $('localerror').textContent = T.localFailed;
      $('url').focus();
    });
  } else if (!params.has('device') && saved === LOCAL && !params.has('change')) {
    localReady.then((ok) => {
      if (ok) return openLocal();
      showForm();
      $('url').focus();
    });
  } else if (server) {
    $('go').disabled = true;
    $('go').textContent = T.checking;
    reachable(server).then((ok) => {
      if (ok) return open(server);
      showForm();
      $('go').disabled = false;
      $('go').textContent = T.go;
      pending = server;
      $('error').textContent = T.unreachable;
      $('anyway').hidden = false;
    });
  } else {
    showForm();
    $('url').focus();
  }
})();
