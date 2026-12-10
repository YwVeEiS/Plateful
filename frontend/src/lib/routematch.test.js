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
  { path: '/more/spools', name: 'spools', more: { group: 'workshop', order: 20 } },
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
  assert.deepEqual(m('/more/spools/extra'), ['spools', {}]);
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
  assert.deepEqual(moreEntries(R, 'workshop', {}).map((r) => r.name), ['spools', 'profiles']);
  assert.deepEqual(moreEntries(R, 'admin', { is_admin: false }), []);
  assert.deepEqual(moreEntries(R, 'admin', { is_admin: true }).map((r) => r.name), ['users']);
});
