// Notes after slicing per account: switched off, hidden ones, sticky ones always visible.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  hintPrefs,
  isExpert,
  visibleHints,
  hiddenCount,
  withHidden,
  withoutHidden,
  mergeLegacy,
  HIDDEN_MAX,
} from './hints.js';

const items = [
  { id: 'nozzle', sticky: true },
  { id: 'short:3', sticky: true },
  { id: 'bed:PETG:smooth' },
  { id: 'supports' },
];
const ids = (xs) => xs.map((x) => x.id);

test('hints: defaults are on, nothing hidden', () => {
  assert.deepEqual(hintPrefs(undefined), { on: true, hidden: [], expert: false });
  assert.deepEqual(hintPrefs({ precheck_hidden: ['a', 3, null] }), { on: true, hidden: ['a'], expert: false });
  assert.deepEqual(hintPrefs({ precheck: false, precheck_hidden: 'x' }), { on: false, hidden: [], expert: false });
});

test('hints: hidden ones go, sticky ones stay', () => {
  const p = { on: true, hidden: ['supports', 'nozzle'] };
  assert.deepEqual(ids(visibleHints(items, p)), ['nozzle', 'short:3', 'bed:PETG:smooth']);
  assert.equal(hiddenCount(items, p), 1);
});

test('hints: switched off shows only real problems', () => {
  const p = { on: false, hidden: ['supports'] };
  assert.deepEqual(ids(visibleHints(items, p)), ['nozzle', 'short:3']);
  assert.equal(hiddenCount(items, p), 0);
  assert.deepEqual(visibleHints([], p), []);
});

test('hints: experienced mode keeps real problems and slicer warnings, drops tips', () => {
  assert.equal(isExpert(undefined), false);
  assert.equal(isExpert({ expert: 'yes' }), false);
  assert.equal(isExpert({ expert: true }), true);
  assert.equal(hintPrefs({ expert: true }).expert, true);
  const list = [...items, { id: 'orca:orca_floating', warn: true }];
  const p = { on: true, hidden: ['supports'], expert: true };
  assert.deepEqual(ids(visibleHints(list, p)), ['nozzle', 'short:3', 'orca:orca_floating']);
  assert.equal(hiddenCount(list, p), 0);
  assert.deepEqual(ids(visibleHints(list, { ...p, hidden: ['orca:orca_floating'] })), ['nozzle', 'short:3']);
  assert.equal(hiddenCount(list, { ...p, hidden: ['orca:orca_floating'] }), 1);
  assert.deepEqual(ids(visibleHints(list, { ...p, on: false })), ['nozzle', 'short:3']);
});

test('hints: hide and show again', () => {
  assert.deepEqual(withHidden(['a', 'b'], 'a'), ['b', 'a']);
  const many = Array.from({ length: HIDDEN_MAX }, (_, i) => `n${i}`);
  const after = withHidden(many, 'new');
  assert.equal(after.length, HIDDEN_MAX);
  assert.equal(after.at(-1), 'new');
  assert.equal(after[0], 'n1');
  assert.deepEqual(withoutHidden(['a', 'b', 'c'], ['b', 'x']), ['a', 'c']);
});

test('hints: notes hidden in this browser before move to the account', () => {
  assert.deepEqual(mergeLegacy(['a'], '["b","a",5,""]'), ['a', 'b']);
  assert.equal(mergeLegacy(['a'], '["a"]'), null);
  assert.equal(mergeLegacy([], null), null);
  assert.equal(mergeLegacy([], '{broken'), null);
  assert.equal(mergeLegacy([], '{"a":1}'), null);
});
