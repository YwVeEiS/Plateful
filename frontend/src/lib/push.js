// Push notifications in the browser: register the service worker, enter the subscription at the server.
import { get, post } from './api.js';

export function pushSupport() {
  if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window))
    return 'unsupported';
  if (!window.isSecureContext) return 'insecure';
  // iPhone/iPad: only from the web app on the home screen
  const ios =
    /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  const standalone = matchMedia('(display-mode: standalone)').matches || navigator.standalone;
  if (ios && !standalone) return 'ios_home';
  return 'ok';
}

async function registration() {
  return (await navigator.serviceWorker.getRegistration()) || (await navigator.serviceWorker.register('sw.js'));
}

function keyBytes(b64) {
  const pad = '='.repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, '+').replace(/_/g, '/'));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

export async function currentSubscription() {
  if (pushSupport() !== 'ok') return null;
  const reg = await navigator.serviceWorker.getRegistration();
  return reg ? reg.pushManager.getSubscription() : null;
}

export async function pushStatus() {
  const sub = await currentSubscription();
  if (!sub) return { subscribed: false, prefs: null };
  return post('/push/status', { endpoint: sub.endpoint });
}

export async function enablePush(prefs) {
  const perm = await Notification.requestPermission();
  if (perm !== 'granted') throw Object.assign(new Error('denied'), { code: 'push_denied' });
  const { key } = await get('/push/key');
  const reg = await registration();
  await navigator.serviceWorker.ready;
  let sub = await reg.pushManager.getSubscription();
  if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) });
  const json = sub.toJSON();
  await post('/push/subscribe', { endpoint: json.endpoint, keys: json.keys, prefs });
}

export async function savePrefs(prefs) {
  const sub = await currentSubscription();
  if (!sub) return;
  const json = sub.toJSON();
  await post('/push/subscribe', { endpoint: json.endpoint, keys: json.keys, prefs });
}

export async function disablePush() {
  const sub = await currentSubscription();
  if (!sub) return;
  await post('/push/unsubscribe', { endpoint: sub.endpoint }).catch(() => {});
  await sub.unsubscribe();
}
