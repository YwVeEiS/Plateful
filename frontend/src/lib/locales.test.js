// German and English must have the same keys and placeholders, also in the area files locales/<lang>/*.js.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync } from 'node:fs';
import baseDe from './locales/de.js';
import baseEn from './locales/en.js';
import { mergeAreas } from './locales/merge.js';

function flatten(obj, prefix = '') {
  return Object.entries(obj).flatMap(([k, v]) =>
    v && typeof v === 'object' ? flatten(v, `${prefix}${k}.`) : [[`${prefix}${k}`, v]],
  );
}

// like import.meta.glob('./locales/<lang>/*.js') in i18n.svelte.js
const areaFiles = (lang) =>
  readdirSync(new URL(`./locales/${lang}/`, import.meta.url))
    .filter((f) => f.endsWith('.js'))
    .sort();
async function areas(lang) {
  const out = {};
  for (const f of areaFiles(lang)) out[`./locales/${lang}/${f}`] = (await import(`./locales/${lang}/${f}`)).default;
  return out;
}

const partsDe = await areas('de');
const partsEn = await areas('en');
const D = Object.fromEntries(flatten(mergeAreas(baseDe, partsDe)));
const E = Object.fromEntries(flatten(mergeAreas(baseEn, partsEn)));
const vars = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

test('gleiche Schlüssel', () => {
  assert.deepEqual(Object.keys(E).sort(), Object.keys(D).sort());
});

test('gleiche Platzhalter', () => {
  for (const k of Object.keys(D)) assert.deepEqual(vars(E[k] ?? ''), vars(D[k]), k);
});

test('Bereichsdateien gibt es in beiden Sprachen', () => {
  assert.deepEqual(areaFiles('en'), areaFiles('de'));
});

test('jede Bereichsdatei hat dieselben Schlüssel in beiden Sprachen', () => {
  for (const f of areaFiles('de')) {
    const d = flatten(partsDe[`./locales/de/${f}`])
      .map(([k]) => k)
      .sort();
    const e = flatten(partsEn[`./locales/en/${f}`])
      .map(([k]) => k)
      .sort();
    assert.ok(d.length, `${f} ist leer`);
    assert.deepEqual(e, d, f);
  }
});

test('Einmischen: ergänzt Bereiche, überschreibt nichts', () => {
  const base = { a: { x: '1' }, b: { y: '2' } };
  const merged = mergeAreas(base, { './de/c.js': { c: { z: '3' } }, './de/a.js': { a: { w: '4' } } });
  assert.deepEqual(merged, { a: { x: '1', w: '4' }, b: { y: '2' }, c: { z: '3' } });
  assert.deepEqual(base, { a: { x: '1' }, b: { y: '2' } }, 'base bleibt unverändert');
  assert.throws(() => mergeAreas(base, { './de/a.js': { a: { x: 'neu' } } }), /a\.js: locale key defined twice: a\.x/);
  assert.throws(() => mergeAreas(base, { './de/a.js': { a: 'kein Bereich' } }), /defined twice: a/);
});

// i18n.svelte.js loads one chunk per language (locales/messages-<lang>.js, built with import.meta.glob, so only as text here)
test('jede Sprache hat ihr Paket und einen Lader', async () => {
  const { readFileSync } = await import('node:fs');
  const read = (f) => readFileSync(new URL(f, import.meta.url), 'utf8');
  const i18n = read('./i18n.svelte.js');
  const langs = JSON.parse(i18n.match(/LANGUAGES = (\[[^\]]*\])/)[1].replace(/'/g, '"'));
  assert.deepEqual(langs, ['de', 'en']);
  const bundle = (lang) => read(`./locales/messages-${lang}.js`).replace(/^\/\/.*\n/gm, '');
  for (const lang of langs) {
    assert.match(i18n, new RegExp(`${lang}: \\(\\) => import\\('\\./locales/messages-${lang}\\.js'\\)`), lang);
    assert.equal(bundle(lang).replaceAll(`/${lang}`, '/LANG'), bundle('de').replaceAll('/de', '/LANG'), lang);
    assert.match(bundle(lang), new RegExp(`import\\.meta\\.glob\\('\\./${lang}/\\*\\.js', \\{ eager: true`));
  }
});
