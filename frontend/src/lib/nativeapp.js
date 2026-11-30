// Läuft die WebApp in der Plateful-App (Tauri am Desktop, Android)? Die Startseite der App öffnet den Server mit
// ?platefulApp=<Adresse der App-Startseite>. Die merken wir uns für „Server wechseln“ und den Slicen-Schalter.
// Ist „Slicen auf diesem Gerät“ an, gibt die Startseite außerdem ?platefulDevice=<Port>.<Geräteschlüssel> mit:
// Dort läuft das eingebaute Backend der App, das Aufträge des Servers slict (lib/device.js).
import { session } from './session.svelte.js';

const KEY = 'plateful-app-origin';
const DEVICE = 'plateful-device';

function init() {
  const params = new URLSearchParams(location.search);
  const origin = params.get('platefulApp');
  if (origin && /^(tauri:\/\/localhost|https?:\/\/tauri\.localhost|https:\/\/appassets\.androidplatform\.net)$/.test(origin)) {
    try {
      localStorage.setItem(KEY, origin);
      // jeder Start aus der App sagt neu, ob auf dem Gerät gesliced wird (Port und Schlüssel ändern sich)
      const dev = /^(\d{2,5})\.([0-9a-f]{64})$/.exec(params.get('platefulDevice') || '');
      if (dev) sessionStorage.setItem(DEVICE, JSON.stringify({ port: Number(dev[1]), key: dev[2] }));
      else sessionStorage.removeItem(DEVICE);
    } catch {
      /* ohne Speicher kein „Server wechseln“ */
    }
  }
  if (params.has('platefulApp') || params.has('platefulDevice')) {
    params.delete('platefulApp');
    params.delete('platefulDevice');
    const qs = params.toString();
    history.replaceState(null, '', `${location.pathname}${qs ? `?${qs}` : ''}${location.hash}`);
  }
}
init();

function appOrigin() {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

/** Adresse der Server-Auswahl in der App, sonst null (normaler Browser). */
export function changeServerUrl() {
  const origin = appOrigin();
  return origin ? `${origin}/index.html?change=1` : null;
}

/** In der App: Adresse, die den lokalen Modus ohne Server startet (Startseite, ?switch=local), sonst null. */
export function localModeUrl() {
  const origin = appOrigin();
  return origin && !isLocalMode() ? `${origin}/index.html?switch=local` : null;
}

/** Läuft die WebApp im lokalen Modus der App (eingebautes Backend auf diesem Gerät)? */
export function isLocalMode() {
  return session.local;
}

/** Slicen auf diesem Gerät: {base, key} des eingebauten Backends, wenn eingeschaltet, sonst null. */
export function deviceSlicer() {
  if (isLocalMode()) return null;
  try {
    const d = JSON.parse(sessionStorage.getItem(DEVICE) || 'null');
    return d?.port && d?.key ? { base: `http://127.0.0.1:${d.port}`, key: d.key } : null;
  } catch {
    return null;
  }
}

/** In der App mit Server: Schalter „Slicen auf dem Server / auf diesem Gerät“. Im Browser und lokal null.
 *  Umschalten geht über die Startseite der App (sie startet das eingebaute Backend bzw. lässt es weg). */
export function deviceSwitch() {
  const origin = appOrigin();
  if (!origin || isLocalMode()) return null;
  return {
    on: !!deviceSlicer(),
    url: (on) => `${origin}/index.html?device=${on ? 1 : 0}`,
  };
}
