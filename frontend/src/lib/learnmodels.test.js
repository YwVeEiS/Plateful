// Learning models (B9): picker groups, links, and texts for every model the backend marks with learn=True.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import baseDe from './locales/de.js';
import baseEn from './locales/en.js';
import { mergeAreas } from './locales/merge.js';
import { sampleGroups, watchKey, checkKey, nextKey, nextHref } from './learnmodels.js';

async function dict(base, lang) {
  const parts = {};
  for (const f of readdirSync(new URL(`./locales/${lang}/`, import.meta.url)).filter((x) => x.endsWith('.js'))) {
    parts[f] = (await import(`./locales/${lang}/${f}`)).default;
  }
  return mergeAreas(base, parts);
}
const lookup = (o, key) => key.split('.').reduce((a, k) => (a == null ? a : a[k]), o);
const de = await dict(baseDe, 'de');
const en = await dict(baseEn, 'en');

const backend = readFileSync(new URL('../../../backend/app/samples.py', import.meta.url), 'utf8');
const catalog = backend.match(/^CATALOG = \(([\s\S]*?)\n\)/m)[1];
const entries = [...catalog.matchAll(/Sample\(\s*"([\w-]+)"([\s\S]*?)\),?(?=\n    Sample\(|$)/g)].map((m) => ({
  id: m[1],
  learn: /learn=True/.test(m[2]),
  next: /next="/.test(m[2]),
}));

test('Lernmodelle aus dem Backend gefunden', () => {
  assert.deepEqual(
    entries.filter((e) => e.learn).map((e) => e.id),
    ['benchy', 'orca-cube', 'voron-cube', 'tolerance', 'stringhell'],
  );
});

test('Texte für jedes Lernmodell in beiden Sprachen', () => {
  for (const d of [de, en]) {
    for (const e of entries.filter((x) => x.learn)) {
      assert.ok(lookup(d, watchKey(e.id)), watchKey(e.id));
      assert.ok(lookup(d, checkKey(e.id)), checkKey(e.id));
      if (e.next) assert.ok(lookup(d, nextKey(e.id)), nextKey(e.id));
    }
    for (const e of entries) assert.ok(lookup(d, `samples.desc.${e.id}`), e.id);
  }
});

test('Gruppen im Picker', () => {
  const models = [
    { id: 'benchy', learn: true },
    { id: 'bunny', learn: false },
    { id: 'tolerance', learn: true },
    { id: 'fdmtest' },
  ];
  const g = sampleGroups(models);
  assert.deepEqual(
    g.learn.map((m) => m.id),
    ['benchy', 'tolerance'],
  );
  assert.deepEqual(
    g.other.map((m) => m.id),
    ['bunny', 'fdmtest'],
  );
  assert.deepEqual(sampleGroups(null), { learn: [], other: [] });
});

test('Link nach dem Druck', () => {
  assert.equal(nextHref(null, { printer_id: 1 }), null);
  assert.equal(nextHref({ id: 'benchy', next: null }, { printer_id: 1 }), null);
  assert.equal(nextHref({ id: 'tolerance', next: '/more/calibrate' }, { printer_id: 3 }), '#/more/calibrate?printer=3');
  assert.equal(nextHref({ id: 'tolerance', next: '/more/calibrate' }, {}), '#/more/calibrate');
});
