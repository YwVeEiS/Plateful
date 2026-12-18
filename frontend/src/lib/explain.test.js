// Every field in "Advanced" (catalog.ADVANCED) and in the profile editor (userprofiles.FILAMENT_FIELDS) has an
// explanation with all parts in both languages, and nothing explains a field that doesn't exist.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import de from './locales/de/explain.js';
import en from './locales/en/explain.js';
import { PARTS, explainParts, hasExplain } from './explain.js';

const backend = (p) => readFileSync(new URL(`../../../backend/app/${p}`, import.meta.url), 'utf8');
function keysBetween(src, start, end) {
  const from = src.indexOf(start);
  const to = src.indexOf(end, from);
  assert.ok(from >= 0 && to > from, `${start} … ${end} nicht gefunden`);
  return [...src.slice(from, to).matchAll(/"key":\s*"(\w+)"/g)].map((m) => m[1]);
}

const advanced = keysBetween(backend('engine/catalog.py'), 'ADVANCED: list[dict] = [', 'ADVANCED_BY_KEY');
const filament = keysBetween(backend('userprofiles.py'), 'FILAMENT_FIELDS: list[dict] = [', 'PROCESS_FIELDS');
const fields = [...new Set([...advanced, ...filament])];

test('Feldlisten aus dem Backend gelesen', () => {
  assert.ok(advanced.length >= 30, `ADVANCED: ${advanced.length}`);
  assert.ok(filament.length >= 10, `FILAMENT_FIELDS: ${filament.length}`);
});

for (const [lang, dict] of [
  ['de', de],
  ['en', en],
]) {
  test(`${lang}: jedes Feld hat alle Teile`, () => {
    for (const k of fields) {
      const e = dict.explain.f[k];
      assert.ok(e, `${lang}: ${k} fehlt`);
      for (const p of PARTS) assert.ok(typeof e[p] === 'string' && e[p].trim().length > 10, `${lang}: ${k}.${p}`);
    }
  });

  test(`${lang}: keine Erklärung ohne Feld`, () => {
    const extra = Object.keys(dict.explain.f).filter((k) => !fields.includes(k));
    assert.deepEqual(extra, []);
  });

  test(`${lang}: kurz genug für ein Blatt`, () => {
    for (const [k, e] of Object.entries(dict.explain.f)) {
      for (const p of PARTS) assert.ok(e[p].length <= 260, `${lang}: ${k}.${p} hat ${e[p].length} Zeichen`);
    }
  });

  test(`${lang}: Überschriften der Teile`, () => {
    for (const p of [...PARTS, 'open']) assert.ok(dict.explain[p], `${lang}: explain.${p}`);
  });
}

test('explainParts: Reihenfolge und fehlende Teile', () => {
  const texts = { 'explain.f.a.what': 'W', 'explain.f.a.example': 'B', 'explain.f.a.when': 'N' };
  const t = (k) => texts[k] ?? k;
  assert.deepEqual(explainParts('a', t), [
    { part: 'what', text: 'W' },
    { part: 'when', text: 'N' },
    { part: 'example', text: 'B' },
  ]);
  assert.deepEqual(explainParts('b', t), []);
  assert.equal(hasExplain('a', t), true);
  assert.equal(hasExplain('b', t), false);
});
