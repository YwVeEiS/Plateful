// "Print failed" help: catalogue complete in de/en, same problems as the backend rules, texts for every rule.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync, readdirSync } from 'node:fs';
import baseDe from './locales/de.js';
import baseEn from './locales/en.js';
import { mergeAreas } from './locales/merge.js';
import {
  PROBLEMS,
  problemsBody,
  openQuestions,
  changeText,
  valueText,
  grouped,
  localeKeys,
  image,
} from './troubleshoot.js';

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
const backend = readFileSync(new URL('../../../backend/app/troubleshoot.py', import.meta.url), 'utf8');

test('Problem-IDs wie im Backend (PROBLEMS) und mit Bild', () => {
  const block = backend.match(/PROBLEMS:[^=]*= \{([\s\S]*?)\n\}/)[1];
  const ids = [...block.matchAll(/^\s+"(\w+)":/gm)].map((m) => m[1]);
  assert.deepEqual(
    PROBLEMS.map((p) => p.id),
    ids,
  );
  for (const p of PROBLEMS) {
    const q = block.match(new RegExp(`"${p.id}": (None|\\(([^)]*)\\))`));
    const want = q[1] === 'None' ? undefined : [...q[2].matchAll(/"(\w+)"/g)].map((m) => m[1]);
    assert.deepEqual(p.question, want, p.id);
    assert.ok(existsSync(new URL(`../../public/${image(p.id)}`, import.meta.url)), image(p.id));
  }
});

test('Katalog vollständig in de und en', () => {
  for (const k of localeKeys()) {
    assert.equal(typeof lookup(de, k), 'string', `de ${k}`);
    assert.equal(typeof lookup(en, k), 'string', `en ${k}`);
  }
});

test('jede Begründung und jeder Tipp aus den Regeln hat einen Text', () => {
  const why = new Set([...backend.matchAll(/"(why_\w+)"/g)].map((m) => m[1]));
  const tips = new Set();
  for (const line of backend.split('\n').filter((l) => /^\s+return .*, \[/.test(l) || /^\s+return main, \[/.test(l))) {
    const list = line.slice(line.indexOf(', ['));
    for (const m of list.matchAll(/(?<!ctx\[)"(\w+)"/g)) tips.add(`tip_${m[1]}`);
  }
  assert.ok(why.size >= 10 && tips.size >= 10, `${why.size} / ${tips.size}`);
  for (const k of [...why, ...tips]) {
    assert.equal(typeof lookup(de, `trouble.${k}`), 'string', `de ${k}`);
    assert.equal(typeof lookup(en, `trouble.${k}`), 'string', `en ${k}`);
  }
  // fields a rule changes have a label
  for (const m of backend.matchAll(/_adv\(ctx, \w+, "[\w.]+", "(\w+)"/g))
    assert.equal(typeof lookup(de, `adv.f.${m[1]}`), 'string', m[1]);
});

test('Antworten und offene Rückfragen', () => {
  assert.deepEqual(
    openQuestions(['warping', 'bed_adhesion', 'stringing']).map((p) => p.id),
    ['stringing', 'bed_adhesion'],
  );
  assert.deepEqual(openQuestions(['stringing'], { stringing: 'between' }), []);
  assert.deepEqual(problemsBody(['bed_adhesion', 'warping'], { bed_adhesion: 'later', warping: 'x' }), [
    { id: 'warping', detail: null },
    { id: 'bed_adhesion', detail: 'later' },
  ]);
});

test('Vorher → Nachher', () => {
  const t = (k) => lookup(de, k) ?? k;
  const fmt = (v) => String(v).replace('.', ',');
  assert.equal(
    changeText(t, { field: 'nozzle_temperature', before: 220, after: 210, unit: '°C' }, fmt),
    'Düse: 220 °C → 210 °C',
  );
  assert.equal(changeText(t, { field: 'supports', before: 'off', after: 'auto' }), 'Stützen: Aus → Automatisch');
  assert.equal(
    changeText(t, { field: 'filament_flow_ratio', before: 0.98, after: 1.01 }, fmt),
    'Flussrate: 0,98 → 1,01',
  );
  assert.equal(valueText(t, 'seam_position', 'back'), 'Hinten');
  assert.equal(valueText(t, 'brim_width', null, 'mm'), '–');
});

test('Vorschläge je Problem gruppiert', () => {
  const g = grouped({
    problems: [
      { id: 'layer_shift', detail: null },
      { id: 'gaps', detail: null },
    ],
    suggestions: [
      { id: 'gaps.flow', problem: 'gaps', scope: 'material' },
      { id: 'gaps.tip.clog', problem: 'gaps', scope: 'tip' },
      { id: 'layer_shift.tip.belts', problem: 'layer_shift', scope: 'tip' },
    ],
  });
  assert.deepEqual(
    g.map((x) => [x.problem, x.main?.id ?? null, x.tips.length]),
    [
      ['layer_shift', null, 1],
      ['gaps', 'gaps.flow', 1],
    ],
  );
  assert.deepEqual(grouped(null), []);
});
