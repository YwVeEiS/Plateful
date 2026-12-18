// Learning path (B5): helpers, and texts for every step of the backend (learn.py STEPS / CALIB_STEPS).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import baseDe from './locales/de.js';
import baseEn from './locales/en.js';
import { mergeAreas } from './locales/merge.js';
import {
  GROUPS,
  titleKey,
  textKey,
  actionKey,
  grouped,
  resultValue,
  slotName,
  uncalibrated,
  nextStep,
  cardVisible,
  actionHref,
  slotHref,
} from './learn.js';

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
const backend = readFileSync(new URL('../../../backend/app/learn.py', import.meta.url), 'utf8');

const calibKinds = [...backend.match(/CALIB_STEPS:[^=]*= \(([\s\S]*?)\n\)/)[1].matchAll(/\("(\w+)",/g)].map(
  (m) => m[1],
);
const plainSteps = [...backend.match(/^STEPS:[^=]*= \(([\s\S]*?)\)\n/m)[1].matchAll(/"(\w+)"/g)].map((m) => m[1]);
const groups = [
  ...new Set([...backend.match(/^GROUPS = \{([\s\S]*?)\}\n/m)[1].matchAll(/: "(\w+)"/g)].map((m) => m[1])),
];

test('Schritte aus dem Backend gefunden', () => {
  assert.deepEqual(calibKinds.slice(0, 5), ['temp', 'flow', 'pa', 'retract', 'mvs']);
  assert.ok(plainSteps.includes('printer') && plainSteps.includes('rated_good'));
  assert.deepEqual([...groups].sort(), [...GROUPS].sort());
});

test('Texte für jeden Schritt in de und en', () => {
  const steps = [...plainSteps.map((id) => ({ id })), ...calibKinds.map((k) => ({ id: `calib_${k}`, kind: k }))];
  for (const d of [de, en]) {
    for (const s of steps) {
      for (const key of [titleKey(s), textKey(s), actionKey(s)]) {
        assert.equal(typeof lookup(d, key), 'string', key);
      }
    }
    for (const g of GROUPS) assert.equal(typeof lookup(d, `learn.group.${g}`), 'string', g);
  }
});

test('Kalibrierschritte nehmen die calib-Texte', () => {
  const s = { id: 'calib_retract', kind: 'retract' };
  assert.equal(titleKey(s), 'calib.kind.retract');
  assert.equal(textKey(s), 'calib.explain.retract');
  assert.equal(actionKey(s), 'learn.action.calibrate');
  assert.equal(titleKey({ id: 'brim' }), 'learn.step.brim');
});

test('grouped: Reihenfolge der Gruppen, leere fallen weg', () => {
  const g = grouped([
    { id: 'a', group: 'practice' },
    { id: 'b', group: 'start' },
    { id: 'c', group: 'practice' },
  ]);
  assert.deepEqual(
    g.map((x) => [x.id, x.steps.map((s) => s.id)]),
    [
      ['start', ['b']],
      ['practice', ['a', 'c']],
    ],
  );
  assert.deepEqual(grouped(null), []);
});

test('resultValue', () => {
  assert.equal(resultValue({ result: { values: { filament_flow_ratio: 0.96 } } }), '0.96');
  assert.equal(resultValue({ result: { values: { enable_pressure_advance: 1, pressure_advance: 0.032 } } }), '0.032');
  assert.equal(
    resultValue({ result: { values: { nozzle_temperature: 215, nozzle_temperature_initial_layer: 220 } } }),
    '215 °C',
  );
  assert.equal(resultValue({ result: { values: { filament_retraction_length: 0.6 } } }), '0.6 mm');
  assert.equal(resultValue({ result: null }), '');
  assert.equal(resultValue(null), '');
});

test('slotName', () => {
  assert.equal(slotName('1'), 'T1');
  assert.equal(slotName('ext', 'Extern'), 'Extern');
  assert.equal(slotName('A2'), 'A2');
  assert.equal(slotName(3), 'T3');
});

test('Karte, nächster Schritt, offene Slots', () => {
  const slots = [
    { printer_id: 1, tool: 0, done: ['flow'] },
    { printer_id: 1, tool: 1, done: [] },
  ];
  assert.deepEqual(
    uncalibrated(slots).map((s) => s.tool),
    [1],
  );
  const data = { hidden: false, next: 'brim', steps: [{ id: 'brim' }], slots: [] };
  assert.equal(nextStep(data).id, 'brim');
  assert.ok(cardVisible(data));
  assert.ok(!cardVisible({ ...data, hidden: true }));
  assert.ok(!cardVisible({ ...data, next: null }));
  assert.ok(cardVisible({ ...data, next: null, slots })); // a slot still to calibrate
  assert.equal(nextStep({ ...data, next: null }), null);
  assert.ok(!cardVisible(null));
});

test('Links', () => {
  assert.equal(actionHref({ id: 'test_print', action: '/print?samples=1' }), '#/print?samples=1');
  assert.equal(
    actionHref({ id: 'calib_flow', kind: 'flow', action: '/more/calibrate' }, { printer_id: 2, tool: 1 }),
    '#/more/calibrate?printer=2&tool=1',
  );
  assert.equal(actionHref({ id: 'printer', action: null }), null);
  assert.equal(slotHref({ printer_id: 3, tool: 0 }), '#/more/calibrate?printer=3&tool=0');
});
