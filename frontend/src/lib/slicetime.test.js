import { test } from 'node:test';
import assert from 'node:assert/strict';
import { sliceSeconds, sliceTimeText } from './slicetime.js';

test('Sekunden kurz', () => {
  assert.equal(sliceSeconds(4.23), '4,2 s');
  assert.equal(sliceSeconds(4.23, 'en'), '4.2 s');
  assert.equal(sliceSeconds(0), '0,0 s');
  assert.equal(sliceSeconds(9.96), '10 s');
  assert.equal(sliceSeconds(42.4), '42 s');
  assert.equal(sliceSeconds(59.6), '1 min');
  assert.equal(sliceSeconds(65), '1 min 5 s');
  assert.equal(sliceSeconds(3725), '1 h 2 min');
  assert.equal(sliceSeconds(null), '');
  assert.equal(sliceSeconds(-1), '');
});

test('Zeile zum Ergebnis', () => {
  assert.deepEqual(sliceTimeText({ duration: 4.2 }), { key: 'slicetime.server', vars: { time: '4,2 s' } });
  assert.deepEqual(sliceTimeText({ duration: 12.5 }, true), { key: 'slicetime.device', vars: { time: '13 s' } });
  // Cache vor der Zeit
  assert.deepEqual(sliceTimeText({ cached: true, slice_seconds: 3 }), { key: 'slicetime.cached', vars: {} });
  // ältere Slices: nur Orcas eigene Zeit
  assert.deepEqual(sliceTimeText({ slice_seconds: 3.04 }, false, 'en'), {
    key: 'slicetime.server',
    vars: { time: '3.0 s' },
  });
  assert.equal(sliceTimeText({ slice_seconds: 0 }), null);
  assert.deepEqual(sliceTimeText({}, true), { key: 'print.sliced_device', vars: {} });
  assert.equal(sliceTimeText(null), null);
});
