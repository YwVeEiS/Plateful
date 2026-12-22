// German and English must have the same keys and placeholders, in every area file locales/<lang>/**/*.js.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { mergeAreas } from './locales/merge.js';
import { areaFiles, areaParts } from './locales/node.js';

function flatten(obj, prefix = '') {
  return Object.entries(obj).flatMap(([k, v]) =>
    v && typeof v === 'object' ? flatten(v, `${prefix}${k}.`) : [[`${prefix}${k}`, v]],
  );
}

const partsDe = await areaParts('de');
const partsEn = await areaParts('en');
const D = Object.fromEntries(flatten(mergeAreas({}, partsDe)));
const E = Object.fromEntries(flatten(mergeAreas({}, partsEn)));
const vars = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

test('gleiche Schlüssel', () => {
  assert.deepEqual(Object.keys(E).sort(), Object.keys(D).sort());
});

test('gleiche Platzhalter', () => {
  for (const k of Object.keys(D)) assert.deepEqual(vars(E[k] ?? ''), vars(D[k]), k);
});

test('keine leeren Texte', () => {
  for (const [lang, dict] of Object.entries({ de: D, en: E })) {
    for (const [k, v] of Object.entries(dict)) {
      assert.equal(typeof v, 'string', `${lang}: ${k}`);
      assert.ok(v.trim(), `${lang}: ${k} ist leer`);
    }
  }
});

test('Bereichsdateien gibt es in beiden Sprachen', () => {
  assert.deepEqual(areaFiles('en'), areaFiles('de'));
});

test('Bereichsdateien sind nach Inhalt benannt, nicht nummeriert', () => {
  for (const f of areaFiles('de')) assert.doesNotMatch(f, /\d\.js$/, f);
});

test('jede Bereichsdatei hat dieselben Schlüssel in beiden Sprachen', () => {
  for (const f of areaFiles('de')) {
    const d = flatten(partsDe[`./de/${f}`])
      .map(([k]) => k)
      .sort();
    const e = flatten(partsEn[`./en/${f}`])
      .map(([k]) => k)
      .sort();
    assert.ok(d.length, `${f} ist leer`);
    assert.deepEqual(e, d, f);
  }
});

// mergeAreas stops at the first clash; this lists all of them with both files
test('kein Bereich überschreibt einen Schlüssel eines anderen', () => {
  for (const [lang, parts] of Object.entries({ de: partsDe, en: partsEn })) {
    const where = {}; // text key → file
    for (const [file, part] of Object.entries(parts)) {
      for (const [k] of flatten(part)) (where[k] ??= []).push(file);
    }
    const keys = Object.keys(where);
    const twice = keys.filter((k) => where[k].length > 1).map((k) => `${k}: ${where[k].join(', ')}`);
    const textAndArea = keys.filter((k) => keys.some((o) => o.startsWith(`${k}.`)));
    assert.deepEqual(twice, [], lang);
    assert.deepEqual(textAndArea, [], lang);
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

// i18n.svelte.js loads one chunk per language (locales/<lang>.js, built with import.meta.glob, so only as text here)
test('jede Sprache hat ihre Sammelstelle und einen Lader', () => {
  const read = (f) => readFileSync(new URL(f, import.meta.url), 'utf8');
  const i18n = read('./i18n.svelte.js');
  const langs = JSON.parse(i18n.match(/LANGUAGES = (\[[^\]]*\])/)[1].replace(/'/g, '"'));
  assert.deepEqual(langs, ['de', 'en']);
  const code = (lang) => read(`./locales/${lang}.js`).replace(/^\/\/.*\n/gm, '');
  for (const lang of langs) {
    assert.match(i18n, new RegExp(`${lang}: \\(\\) => import\\('\\./locales/${lang}\\.js'\\)`), lang);
    assert.equal(code(lang).replaceAll(`/${lang}/`, '/LANG/'), code('de').replaceAll('/de/', '/LANG/'), lang);
    assert.match(code(lang), new RegExp(`import\\.meta\\.glob\\('\\./${lang}/\\*\\*/\\*\\.js', \\{ eager: true`));
  }
});
