// More colours than slots: what the print setup and the printer page make of a swap plan.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  swapIns,
  colorFor,
  sharesSlot,
  summary,
  startChanges,
  applySuggestion,
  openSwaps,
  withSwaps,
  canConfirm,
} from './swaps.js';

const plan = {
  known: true,
  colors: 5,
  slots: 4,
  swaps: [{ n: 1, tool: 0, from: [4], to: [0], live: true, pause: 21, after: 20 }],
  conflicts: [],
  start: [{ tool: 0, filament: 4, color: '#FF00FF', ok: false }],
};

test('swapIns: the filaments that come into a slot later', () => {
  assert.deepEqual([...swapIns(plan)], [0]);
  assert.deepEqual([...swapIns(null)], []);
});

test('colorFor: swapped-in filaments keep their own colour, the others show the spool', () => {
  assert.equal(colorFor(0, { plan, own: '#ff0000', spool: '#ff00ff' }), '#ff0000');
  assert.equal(colorFor(4, { plan, own: '#ff00ff', spool: '#ee00ee' }), '#ee00ee');
  assert.equal(colorFor(1, { plan: null, own: '#00ff00', spool: null }), '#00ff00');
});

test('sharesSlot: only different colours on one slot count', () => {
  const same = (a, b) => a === b;
  assert.equal(sharesSlot([0, 1, 0], ['#f00', '#0f0', '#00f'], [0, 1, 2], same), true);
  assert.equal(sharesSlot([0, 1, 0], ['#f00', '#0f0', '#f00'], [0, 1, 2], same), false);
  assert.equal(sharesSlot([0, 1, 0], ['#f00', '#0f0', '#00f'], [0, 1], same), false); // not shown
  assert.equal(sharesSlot([0, -1, 0], ['#f00', '#0f0', '#f00'], [0, 1, 2], same), false);
});

test('summary: nothing to say without swaps and conflicts or without layer data', () => {
  assert.deepEqual(summary(plan), { colors: 5, slots: 4, swaps: 1, live: 1, conflicts: 0 });
  assert.equal(summary({ ...plan, swaps: [] }), null);
  assert.equal(summary({ ...plan, known: false }), null);
  assert.equal(summary({ ...plan, swaps: [], conflicts: [{ a: 1, b: 2 }] }).conflicts, 1);
});

test('startChanges: slots whose first colour is not loaded', () => {
  assert.equal(startChanges(plan).length, 1);
  assert.equal(startChanges({ start: [{ ok: true }] }).length, 0);
});

test('applySuggestion: unused filaments keep their slot', () => {
  assert.deepEqual(applySuggestion([0, 1, 2, 3, 3], [0, 1, 2, -1, 0]), [0, 1, 2, 3, 0]);
});

test('openSwaps, canConfirm: due and waiting swaps; parked tools only in the pause', () => {
  const job = {
    options: {
      swaps: [
        { n: 1, state: 'done' },
        { n: 2, state: 'due', live: false },
        { n: 3, state: 'waiting' },
        { n: 4, state: 'pending' },
      ],
    },
  };
  assert.deepEqual(
    openSwaps(job).map((s) => s.n),
    [2, 3],
  );
  assert.equal(canConfirm({ state: 'due', live: false }), false);
  assert.equal(canConfirm({ state: 'due', live: true }), true);
  assert.equal(canConfirm({ state: 'waiting', live: false }), true);
  assert.equal(canConfirm({ state: 'pending', live: true }), false);
  assert.deepEqual(openSwaps(null), []);
});

test('withSwaps: replaces only the swaps', () => {
  const j = withSwaps({ id: 1, options: { skip: ['a'] } }, [{ n: 1 }]);
  assert.deepEqual(j.options, { skip: ['a'], swaps: [{ n: 1 }] });
});
