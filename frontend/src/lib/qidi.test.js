import { test } from 'node:test';
import assert from 'node:assert/strict';
import { isQidiModel, hasQidiBox } from './qidi.js';

test('QIDI models by catalog id', () => {
  assert.equal(isQidiModel('orca:Qidi X-Plus 4 0.4 nozzle'), true);
  assert.equal(isQidiModel('orca:Qidi Q2 0.4 nozzle'), true);
  assert.equal(isQidiModel('snapmaker_u1'), false);
  assert.equal(isQidiModel(null), false);
});

test('QIDI Box from the printer state', () => {
  assert.equal(hasQidiBox({ changer: 'qidi_box' }), true);
  assert.equal(hasQidiBox({ changer: null }), false);
  assert.equal(hasQidiBox(undefined), false);
});
