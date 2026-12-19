// Lanes set by hand: which printers, which filaments are in the wrong lane, the 1:1 preselection.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixedLanes, wrongLanes, ownLanes } from './lanes.js';

test('fixedLanes: lanes set by hand where the printer allows it (Klipper), not the U1', () => {
  const klipper = { manual_lanes: true };
  const u1 = { manual_lanes: false, filament_system: 'toolchanger' };
  const bambu = { manual_lanes: false, filament_system: 'ams' };
  assert.equal(fixedLanes({ capabilities: klipper, settings: { lanes: 4 } }), true);
  assert.equal(fixedLanes({ capabilities: klipper, settings: {} }), false);
  assert.equal(fixedLanes({ capabilities: klipper, settings: { lanes: 0 } }), false);
  assert.equal(fixedLanes({ capabilities: u1, settings: { lanes: 4 } }), false);
  assert.equal(fixedLanes({ capabilities: bambu, settings: { lanes: 4 } }), false);
  assert.equal(fixedLanes({ settings: { lanes: 4 } }), false); // no capabilities: nothing by hand
  assert.equal(fixedLanes(null), false);
});

test('wrongLanes: only used filaments out of their lane', () => {
  assert.deepEqual(wrongLanes([0, 1, 2]), []);
  assert.deepEqual(wrongLanes([1, 0, 2]), [1, 2]);
  assert.deepEqual(wrongLanes([0, -1, 3]), [3]);
  assert.deepEqual(wrongLanes([1, 0], [0]), [1]);
});

test('ownLanes: lane n where it has a filament', () => {
  const tools = [{ index: 0 }, { index: 1 }, { index: 3 }];
  assert.deepEqual(ownLanes([1, 0, 0, 1], tools), [0, 1, 0, 3]);
  assert.deepEqual(ownLanes([], tools), []);
});
