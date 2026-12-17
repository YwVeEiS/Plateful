// Material guide (B4): reads lib/materials.js, has no data of its own beyond the order and the signpost.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { GUIDE, NEEDS, guideKey, facts } from './materialguide.js';
import { MATERIALS } from './materials.js';

test('jede Karte hat Materialdaten', () => {
  for (const k of GUIDE) assert.ok(MATERIALS[k], k);
});

test('der Wegweiser zeigt nur Materialien mit Karte', () => {
  for (const n of NEEDS) for (const k of n.pick) assert.ok(GUIDE.includes(k), `${n.id}: ${k}`);
  assert.deepEqual(NEEDS.find((n) => n.id === 'outdoor').pick, ['ASA']);
  assert.deepEqual(NEEDS.find((n) => n.id === 'flexible').pick, ['TPU']);
});

test('Filamentnamen finden ihre Karte', () => {
  assert.equal(guideKey('PETG HF'), 'PETG');
  assert.equal(guideKey('PLA Basic'), 'PLA');
  assert.equal(guideKey('PA6-CF'), 'PA');
  assert.equal(guideKey('PET-CF'), 'PET-CF');
  assert.equal(guideKey('TPU 95A'), 'TPU');
  assert.equal(guideKey('PVA'), null, 'Stützmaterial hat keine Karte');
  assert.equal(guideKey('HIPS'), null);
  assert.equal(guideKey(''), null);
});

test('Fakten kommen aus materials.js', () => {
  const petg = facts('PETG');
  assert.deepEqual(petg.nozzle, MATERIALS.PETG.nozzle);
  assert.deepEqual(petg.plates.good[0], 'textured', 'texturiert zuerst');
  assert.ok(petg.plates.avoid.includes('smooth'));
  assert.ok(petg.plates.avoid.includes('cool'));
  assert.equal(petg.dryNeed, 'often');
  assert.equal(petg.enclosure, 'no');
  assert.equal(petg.ams, true);
});

test('TPU nicht durchs AMS, ASA braucht ein Gehäuse, PA immer trocknen', () => {
  assert.equal(facts('TPU').ams, false);
  assert.equal(facts('ASA').enclosure, 'needed');
  assert.equal(facts('PET-CF').enclosure, 'better');
  assert.equal(facts('PA').dryNeed, 'always');
  assert.equal(facts('PLA').dryNeed, 'rarely');
  assert.equal(facts('NOPE'), null);
});
