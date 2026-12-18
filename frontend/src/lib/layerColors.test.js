import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  hex,
  toolColors,
  usedTools,
  filamentLegend,
  pickMode,
  rememberMode,
  loadModes,
  saveModes,
  MODE_KEY,
} from './layerColors.js';

test('Hex-Farben', () => {
  assert.equal(hex('#FF3B30'), '#FF3B30');
  assert.equal(hex('ff3b30ff'), '#ff3b30');
  assert.equal(hex('rot'), null);
  assert.equal(hex(null), null);
});

test('Farbe je Werkzeug: Spule vor G-Code', () => {
  assert.deepEqual(toolColors([{ color: '#00FF00' }, { color: null }], ['#111111', '#222222', '#333333']), [
    '#00FF00',
    '#222222',
    '#333333',
  ]);
  assert.deepEqual(toolColors([], []), ['#c9ccd1']);
  assert.deepEqual(toolColors([{ color: 'x' }], []), ['#c9ccd1']);
});

test('benutzte Werkzeuge', () => {
  assert.deepEqual(usedTools(new Uint8Array([2, 0, 2, 0, 3])), [0, 2, 3]);
  assert.deepEqual(usedTools(new Uint8Array([])), []);
});

test('Legende nur für benutzte Filamente', () => {
  const fil = [
    { color: '#FF0000', type: 'PLA', slot: '2' },
    { color: null, type: 'PETG', slot: 'A1' },
  ];
  assert.deepEqual(filamentLegend(fil, ['#000000', '#0000FF'], [0, 1]), [
    { tool: 0, color: '#FF0000', type: 'PLA', slot: '2' },
    { tool: 1, color: '#0000FF', type: 'PETG', slot: 'A1' },
  ]);
  assert.deepEqual(filamentLegend(fil, [], [1]), [{ tool: 1, color: '#c9ccd1', type: 'PETG', slot: 'A1' }]);
  assert.deepEqual(filamentLegend([], ['#123456'], [0]), [{ tool: 0, color: '#123456', type: null, slot: null }]);
});

test('Voreinstellung und gemerkte Wahl', () => {
  assert.equal(pickMode(null, true), 'tool');
  assert.equal(pickMode(null, false), 'type');
  assert.equal(pickMode({ multi: 'type' }, true), 'type');
  assert.equal(pickMode({ multi: 'type' }, false), 'type');
  assert.equal(pickMode({ single: 'tool' }, true), 'tool');
  assert.equal(pickMode({ single: 'tool' }, false), 'tool');
  assert.equal(pickMode({ single: 'quatsch' }, false), 'type');
  assert.deepEqual(rememberMode(null, true, 'type'), { multi: 'type' });
  assert.deepEqual(rememberMode({ multi: 'type' }, false, 'tool'), { multi: 'type', single: 'tool' });
});

test('Speichern und Laden', () => {
  const m = new Map();
  const storage = { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v) };
  assert.equal(loadModes(storage), null);
  saveModes({ multi: 'type' }, storage);
  assert.deepEqual(loadModes(storage), { multi: 'type' });
  m.set(MODE_KEY, '{kaputt');
  assert.equal(loadModes(storage), null);
  assert.equal(loadModes(undefined), null);
  saveModes(
    {},
    {
      setItem() {
        throw new Error('voll');
      },
    },
  );
});
