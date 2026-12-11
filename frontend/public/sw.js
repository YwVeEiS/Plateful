// Plateful's service worker: only for push notifications (no offline cache).
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));

self.addEventListener('push', (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { title: 'Plateful', body: event.data ? event.data.text() : '' };
  }
  // buttons (failure detection: "resume (false alarm)", "cancel"): each one is a POST to the server's own API
  const actions = (Array.isArray(data.actions) ? data.actions : []).filter((a) => a && a.action && isApi(a.post));
  event.waitUntil(
    self.registration.showNotification(data.title || 'Plateful', {
      body: data.body || '',
      tag: data.tag,
      renotify: !!data.tag,
      icon: 'icon-192.png',
      badge: 'icon-192.png',
      image: data.image ? new URL(data.image.replace(/^\//, ''), self.registration.scope).href : undefined,
      actions: actions.map((a) => ({ action: a.action, title: a.title })),
      data: { url: data.url || '#/', actions },
    }),
  );
});

// only paths of Plateful's API (relative to the web app), never another host
function isApi(path) {
  return typeof path === 'string' && /^\/api\/[\w\-/]+$/.test(path);
}

async function runAction(a) {
  const res = await fetch(new URL(a.post.replace(/^\//, ''), self.registration.scope).href, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json', 'X-Plateful': '1' },
    body: JSON.stringify(a.body || {}),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
}

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const action = event.action && (event.notification.data?.actions || []).find((a) => a.action === event.action);
  if (action) {
    event.waitUntil(
      runAction(action).catch(() =>
        // didn't work (e.g. signed out): open the page instead, there it can be done by hand
        openPage(event.notification.data?.url),
      ),
    );
    return;
  }
  event.waitUntil(openPage(event.notification.data?.url));
});

function openPage(url) {
  const target = new URL(url || '#/', self.registration.scope).href;
  return (async () => {
    const all = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    for (const c of all) {
      if (c.url.startsWith(self.registration.scope)) {
        await c.focus();
        c.navigate?.(target);
        return;
      }
    }
    await self.clients.openWindow(target);
  })();
}
