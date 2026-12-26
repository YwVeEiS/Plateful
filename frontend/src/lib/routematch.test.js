import { test } from 'node:test';
import assert from 'node:assert/strict';
import { matchRoute, allowed, parentPath, moreEntries } from './routematch.js';

const R = [
  { path: '/', name: 'home' },
  { path: '/printer/:id', name: 'printer' },
  { path: '/more', name: 'more' },
  { path: '/more/profiles', name: 'profiles', more: { group: 'workshop', order: 40 } },
  { path: '/more/profiles/:id', name: 'profile' },
  { path: '/more/users', name: 'users', role: 'admin', more: { group: 'admin', order: 10 } },
  { path: '/more/materials', name: 'materials', more: { group: 'workshop', order: 20 } },
];
const m = (path) => {
  const r = matchRoute(R, path.split('/').filter(Boolean));
  return r && [r.route.name, r.params];
};

test('Seiten werden gefunden', () => {
  assert.deepEqual(m('/'), ['home', {}]);
  assert.deepEqual(m('/printer/7'), ['printer', { id: '7' }]);
  assert.deepEqual(m('/more'), ['more', {}]);
  assert.deepEqual(m('/more/profiles'), ['profiles', {}]);
  assert.deepEqual(m('/more/profiles/3'), ['profile', { id: '3' }]);
});

test('Unbekanntes fällt auf die nächsthöhere Seite zurück', () => {
  assert.deepEqual(m('/printer'), ['home', {}]);
  assert.deepEqual(m('/gibtsnicht'), ['home', {}]);
  assert.deepEqual(m('/more/gibtsnicht'), ['more', {}]);
  assert.deepEqual(m('/more/materials/extra'), ['materials', {}]);
});

test('Rollen', () => {
  const users = R.find((r) => r.name === 'users');
  assert.equal(allowed(users, { is_admin: true }), true);
  assert.equal(allowed(users, { is_admin: false }), false);
  assert.equal(allowed(R[0], { is_admin: false }), true);
  assert.equal(parentPath(users), '/more');
  assert.equal(parentPath(R[1]), '/printer');
});

test('Mehr-Einträge je Gruppe, sortiert, nach Rolle', () => {
  assert.deepEqual(
    moreEntries(R, 'workshop', {}).map((r) => r.name),
    ['materials', 'profiles'],
  );
  assert.deepEqual(moreEntries(R, 'admin', { is_admin: false }), []);
  assert.deepEqual(
    moreEntries(R, 'admin', { is_admin: true }).map((r) => r.name),
    ['users'],
  );
});

test('Wunschkonten nur auf freigegebenen Seiten (Erlaubnisliste)', async () => {
  const { fallbackPath } = await import('./routematch.js');
  const req = { is_requester: true, is_admin: false };
  const W = [
    { path: '/', name: 'printers' },
    { path: '/wishes', name: 'wishes', requester: true },
    { path: '/more', name: 'more', requester: true },
    { path: '/more/stats', name: 'stats', more: { group: 'workshop' } },
    { path: '/more/about', name: 'about', requester: true, more: { group: 'end' } },
    { path: '/more/users', name: 'users', role: 'admin', requester: false, more: { group: 'admin' } },
  ];
  assert.deepEqual(
    W.filter((r) => allowed(r, req)).map((r) => r.name),
    ['wishes', 'more', 'about'],
  );
  assert.equal(fallbackPath(W[0], req), '/wishes');
  assert.equal(fallbackPath(W[3], { is_admin: false }), '/more');
  assert.deepEqual(moreEntries(W, 'workshop', req), []);
  assert.deepEqual(
    moreEntries(W, 'end', req).map((r) => r.name),
    ['about'],
  );
  // admins and users are not limited by the flag
  assert.equal(allowed(W[0], { is_admin: false }), true);
});

test('Seitenregister: Wunschkonten bekommen nur ausgewählte Seiten', async () => {
  // routes.js loads the pages through lib/lazy.svelte.js (Svelte runes), so read the paths as text
  const { readFileSync } = await import('node:fs');
  const src = readFileSync(new URL('../pages/routes.js', import.meta.url), 'utf8');
  // one route per match: from its path up to the next path, on one line or spread over several
  const open = [...src.matchAll(/path: '([^']+)'((?:(?!path: ')[\s\S])*)/g)]
    .filter((m) => /requester: true/.test(m[2]))
    .map((m) => m[1])
    .sort();
  assert.deepEqual(open, [
    '/library',
    '/more',
    '/more/about',
    '/more/account',
    '/more/accounts',
    '/more/appearance',
    '/more/hints',
    '/more/notifications',
    '/print',
    '/search',
    '/wishes',
  ]);
});
