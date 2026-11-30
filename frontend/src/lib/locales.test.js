// Deutsch und Englisch müssen dieselben Schlüssel und Platzhalter haben.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import de from './locales/de.js';
import en from './locales/en.js';

function flatten(obj, prefix = '') {
  return Object.entries(obj).flatMap(([k, v]) =>
    v && typeof v === 'object' ? flatten(v, `${prefix}${k}.`) : [[`${prefix}${k}`, v]],
  );
}

const D = Object.fromEntries(flatten(de));
const E = Object.fromEntries(flatten(en));
const vars = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

test('gleiche Schlüssel', () => {
  assert.deepEqual(Object.keys(E).sort(), Object.keys(D).sort());
});

test('gleiche Platzhalter', () => {
  for (const k of Object.keys(D)) assert.deepEqual(vars(E[k] ?? ''), vars(D[k]), k);
});
