import { test } from 'node:test';
import assert from 'node:assert/strict';
import { orderCounts, printerFits, sortedOrders, wantsFrom } from './queue.js';

test('open orders by position, ended ones newest first', () => {
  const list = [
    { id: 1, status: 'done', position: 1 },
    { id: 2, status: 'waiting', position: 5 },
    { id: 3, status: 'ready', position: 2 },
    { id: 4, status: 'cancelled', position: 3 },
    { id: 5, status: 'printing', position: 2 },
  ];
  const { open, ended } = sortedOrders(list);
  assert.deepEqual(
    open.map((o) => o.id),
    [3, 5, 2],
  );
  assert.deepEqual(
    ended.map((o) => o.id),
    [4, 1],
  );
  assert.deepEqual(orderCounts(list), { waiting: 1, ready: 1 });
});

test('wished colours come from the mapped tools, else from the file', () => {
  const tools = [
    { index: 0, type: 'PLA', color: '#FF0000' },
    { index: 3, type: 'PETG', color: '#00FF00' },
  ];
  const fil = [
    { type: 'PLA', color: '#111111' },
    { type: null, color: '#222222' },
    { type: 'ABS', color: null },
  ];
  assert.deepEqual(wantsFrom(fil, [3, 9, 0], tools), [
    { type: 'PETG', color: '#00FF00' },
    { type: null, color: '#222222' },
    { type: 'PLA', color: '#FF0000' },
  ]);
});

test('printer fits: material, colour mode, unknown filament', () => {
  const p = {
    state: {
      tools: [
        { index: 0, type: 'PLA', color: '#B01818' },
        { index: 1, type: 'PET', color: '#FFFFFF' },
      ],
    },
  };
  const red = [{ type: 'PLA', color: '#E02020' }];
  assert.equal(printerFits(red, p, 'similar'), true);
  assert.equal(printerFits(red, p, 'exact'), false);
  assert.equal(printerFits([{ type: 'PETG', color: '#FCFCFC' }], p, 'exact'), true);
  assert.equal(printerFits([{ type: 'ABS', color: null }], p, 'any'), false);
  assert.equal(printerFits([{ type: 'PLA', color: '#FF8000' }], p, 'similar'), false);
  const unknown = { state: { tools: [] } };
  assert.equal(printerFits(red, unknown, 'any'), true);
  assert.equal(printerFits(red, unknown, 'similar'), false);
  const notFed = { state: { tools: [{ index: 0, type: 'PLA', color: '#E02020', loaded: false }] } };
  assert.equal(printerFits(red, notFed, 'similar'), false);
});
