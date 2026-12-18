// Is the web app running in the Plateful app (Tauri on desktop, Android, iOS)? The app's start page opens the server with
// ?platefulApp=<address of the app's start page>. We remember it for "Change server" and the slicing switch.
// If "Slice on this device" is on, the start page also passes ?platefulDevice=<port>.<device key>:
// the app's built-in backend runs there and slices jobs from the server (lib/device.js).
import { session } from './session.svelte.js';
import { platformOf } from './sharehint.js';

const KEY = 'plateful-app-origin';
const DEVICE = 'plateful-device';

function init() {
  const params = new URLSearchParams(location.search);
  const origin = params.get('platefulApp');
  if (
    origin &&
    /^(tauri:\/\/localhost|https?:\/\/tauri\.localhost|https:\/\/appassets\.androidplatform\.net|plateful:\/\/app)$/.test(
      origin,
    )
  ) {
    try {
      localStorage.setItem(KEY, origin);
      // every start from the app says anew whether slicing happens on the device (port and key change)
      const dev = /^(\d{2,5})\.([0-9a-f]{64})$/.exec(params.get('platefulDevice') || '');
      if (dev) sessionStorage.setItem(DEVICE, JSON.stringify({ port: Number(dev[1]), key: dev[2] }));
      else sessionStorage.removeItem(DEVICE);
    } catch {
      /* without storage there is no "Change server" */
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

/** Platform of the app ('android', 'desktop', 'ios'), null in a normal browser. */
export function appPlatform() {
  return platformOf(appOrigin());
}

/** Address of the server choice in the app, otherwise null (normal browser). */
export function changeServerUrl() {
  const origin = appOrigin();
  return origin ? `${origin}/index.html?change=1` : null;
}

/** In the app: address that starts local mode without a server (start page, ?switch=local), otherwise null. */
export function localModeUrl() {
  const origin = appOrigin();
  return origin && !isLocalMode() ? `${origin}/index.html?switch=local` : null;
}

/** Is the web app running in the app's local mode (built-in backend on this device)? */
export function isLocalMode() {
  return session.local;
}

/** Slicing on this device: {base, key} of the built-in backend when switched on, otherwise null. */
export function deviceSlicer() {
  if (isLocalMode()) return null;
  try {
    const d = JSON.parse(sessionStorage.getItem(DEVICE) || 'null');
    return d?.port && d?.key ? { base: `http://127.0.0.1:${d.port}`, key: d.key } : null;
  } catch {
    return null;
  }
}

/** In the app with a server: switch "Slice on the server / on this device". null in the browser and locally.
 *  Switching goes through the app's start page (it starts the built-in backend or leaves it out). */
export function deviceSwitch() {
  const origin = appOrigin();
  if (!origin || isLocalMode()) return null;
  return {
    on: !!deviceSlicer(),
    url: (on) => `${origin}/index.html?device=${on ? 1 : 0}`,
  };
}
