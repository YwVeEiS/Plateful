import { test } from 'node:test';
import assert from 'node:assert/strict';
import { formatValue, percent, bandValue, flowView, towerBands, changes, nextTest } from './calib.js';

test('values as the user reads them', () => {
  assert.equal(formatValue('filament_flow_ratio', 0.98), '0.98');
  assert.equal(formatValue('filament_flow_ratio', 1), '1');
  assert.equal(formatValue('pressure_advance', 0.0245), '0.0245');
  assert.equal(formatValue('pressure_advance', 0), '0');
  assert.equal(formatValue('nozzle_temperature', 215), '215 °C');
  assert.equal(formatValue('enable_pressure_advance', true), '✓');
  assert.equal(formatValue('nozzle_temperature', null), '–');
  assert.equal(bandValue('temp', 225), '225 °C');
  assert.equal(bandValue('pa', 0.012), '0.012');
});

test('flow offsets in percent', () => {
  assert.equal(percent(0.02), '+2 %');
  assert.equal(percent(-0.015), '−1,5 %');
  assert.equal(percent(0), '±0 %');
});

test('flow plate as a top view: back row at the top', () => {
  const v = flowView({ fields: [
    { n: 1, offset: 0.01, box: [100, 150, 130, 180] },
    { n: 2, offset: -0.01, box: [100, 110, 130, 140] },
  ] }, 0);
  assert.equal(v.viewBox, '0 0 30 70');
  assert.deepEqual(v.fields[0], { n: 1, offset: 0.01, x: 0, y: 0, w: 30, h: 30 });
  assert.equal(v.fields[1].y, 40);
  assert.deepEqual(flowView({}).fields, []);
});

test('tower bands from the top, changes, next test', () => {
  assert.deepEqual(towerBands({ bands: [{ n: 1, z0: 0 }, { n: 2, z0: 10 }] }).map((b) => b.n), [2, 1]);
  assert.deepEqual(changes({ a: 1 }, { a: 2, b: 3 }), [{ key: 'a', old: 1, new: 2 }, { key: 'b', old: undefined, new: 3 }]);
  const tests = [{ kind: 'temp', available: true }, { kind: 'flow', available: false }, { kind: 'pa', available: true }];
  assert.equal(nextTest(tests, 'temp'), 'pa');
  assert.equal(nextTest(tests, 'pa'), null);
});
