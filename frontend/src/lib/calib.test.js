import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  formatValue,
  percent,
  bandValue,
  bandHeight,
  flowView,
  towerBands,
  changes,
  nextTest,
  RANGE_INPUT,
  clearance,
  fitView,
  overhangView,
  flowCaliDefault,
  measureBody,
} from './calib.js';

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
  const v = flowView(
    {
      fields: [
        { n: 1, offset: 0.01, box: [100, 150, 130, 180] },
        { n: 2, offset: -0.01, box: [100, 110, 130, 140] },
      ],
    },
    0,
  );
  assert.equal(v.viewBox, '0 0 30 70');
  assert.deepEqual(v.fields[0], { n: 1, offset: 0.01, x: 0, y: 0, w: 30, h: 30 });
  assert.equal(v.fields[1].y, 40);
  assert.deepEqual(flowView({}).fields, []);
});

test('tower bands from the top, changes, next test', () => {
  assert.deepEqual(
    towerBands({
      bands: [
        { n: 1, z0: 0 },
        { n: 2, z0: 10 },
      ],
    }).map((b) => b.n),
    [2, 1],
  );
  assert.deepEqual(changes({ a: 1 }, { a: 2, b: 3 }), [
    { key: 'a', old: 1, new: 2 },
    { key: 'b', old: undefined, new: 3 },
  ]);
  const tests = [
    { kind: 'temp', available: true },
    { kind: 'flow', available: false },
    { kind: 'pa', available: true },
  ];
  assert.equal(nextTest(tests, 'temp'), 'pa');
  assert.equal(nextTest(tests, 'pa'), null);
});

test('retraction and max volumetric speed (K1)', () => {
  assert.equal(formatValue('filament_retraction_length', 0.8), '0.8 mm');
  assert.equal(formatValue('filament_retraction_length', 0), '0 mm');
  assert.equal(formatValue('filament_retraction_speed', 30), '30 mm/s');
  assert.equal(formatValue('filament_max_volumetric_speed', 18.5), '18.5 mm³/s');
  assert.equal(formatValue('filament_max_volumetric_speed', null), '–');
  assert.equal(bandValue('retract', 0.3), '0.3 mm');
  assert.equal(bandValue('retract_speed', 24), '24 mm/s');
  assert.equal(bandValue('mvs', 12.5), '12.5 mm³/s');
  assert.deepEqual(bandHeight({ z0: 0.4, z1: 1.4 }), { a: '0.4', b: '1.4' });
  assert.deepEqual(bandHeight({ z0: 3, z1: 4 }), { a: '3', b: '4' });
  assert.equal(RANGE_INPUT.mvs.unit, 'mm³/s');
  const tests = ['temp', 'flow', 'pa', 'retract', 'retract_speed', 'mvs'].map((kind) => ({
    kind,
    available: true,
    optional: kind === 'retract_speed',
  }));
  assert.equal(nextTest(tests, 'pa'), 'retract');
  assert.equal(nextTest(tests, 'retract'), 'mvs'); // the speed test is optional
  assert.equal(nextTest(tests, 'retract_speed'), 'mvs');
});

test('fit and shrinkage (K2)', () => {
  assert.equal(formatValue('filament_shrink', 99.5), '99.5 %');
  assert.equal(formatValue('filament_shrinkage_compensation_z', 100), '100 %');
  assert.equal(formatValue('xy_hole_compensation', 0.05), '0.05 mm');
  assert.equal(clearance(0), '0 mm');
  assert.equal(clearance(0.2), '0.2 mm');
  const v = fitView({
    bar: [57.94, 14.4],
    pin: 2,
    holes: [
      { n: 1, clearance: 0, x: 5.46, y: 9.5, af: 6 },
      { n: 2, clearance: 0.4, x: 52, y: 9.5, af: 6.8 },
    ],
  });
  assert.equal(v.viewBox, '0 0 61.9 18.4');
  assert.equal(v.holes[0].cx, 7.5);
  assert.equal(v.holes[0].cy, 6.9); // 14.4 − 9.5 + 2: y down
  assert.equal(v.holes[0].points.split(' ').length, 6);
  assert.equal(v.holes[0].points.split(' ')[0], '11,6.9'); // a corner to the right (r = 6 / √3)
  assert.ok(v.holes[1].r > v.holes[0].r);
  assert.deepEqual(fitView(null).holes, []);
  assert.deepEqual(measureBody({ x: '99,4', y: 100, z: '' }), { x: 99.4, y: 100, z: null });
  assert.ok(Number.isNaN(measureBody({ x: 'abc' }).x));
  const tests = ['mvs', 'fit', 'shrink'].map((kind) => ({ kind, available: true }));
  assert.equal(nextTest(tests, 'fit'), 'shrink');
  assert.equal(nextTest(tests, 'shrink'), null);
  assert.equal(nextTest(tests, 'mvs'), 'fit');
});

test('overhang test (K3): values and drawings', () => {
  assert.equal(formatValue('overhang_angle', 55), '55°');
  assert.equal(formatValue('bridge_length', 40), '40 mm');
  const lay = {
    fins: [30, 45, 70].map((a, i) => ({ n: i + 1, angle: a, base: 5, height: 8 })),
    bridges: [10, 50].map((l, i) => ({ n: i + 1, length: l, pillar: 4, height: 6, deck: 1.2 })),
    max_angle: 65,
  };
  const v = overhangView(lay);
  assert.equal(v.maxAngle, 65);
  assert.deepEqual(
    v.fins.map((f) => f.angle),
    [30, 45, 70],
  );
  // one scale for all fins: the 70° one sets the width; a 45° fin leans out by its height
  assert.ok(v.fins.every((f) => f.viewBox === v.fins[0].viewBox));
  assert.equal(v.fins[1].points, '1,9 6,9 14,1 1,1');
  assert.equal(v.bridges[0].points.split(' ').length, 8);
  assert.equal(v.bridges[1].viewBox, '0 0 60 8');
  assert.deepEqual(overhangView(null), { fins: [], bridges: [], maxAngle: null });
});

test('flowCaliDefault: off only when every used slot has a pressure advance', () => {
  assert.equal(flowCaliDefault({ 0: true, 1: false }, [0]), false);
  assert.equal(flowCaliDefault({ 0: true, 1: false }, [0, 1]), true);
  assert.equal(flowCaliDefault({ 0: true, 1: true }, [1, 0, 0]), false);
  assert.equal(flowCaliDefault({}, [2]), true);
  assert.equal(flowCaliDefault(null, [0]), true);
  assert.equal(flowCaliDefault({ 0: true }, []), true);
});
