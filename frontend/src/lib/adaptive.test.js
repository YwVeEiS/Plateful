import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { heightAt, layerCount, uniformCount, span, chartPaths, rangesWithHeight } from './adaptive.js';
import { payload, partsKey } from './parts.js';

// first layer 0.25, then 0.1 up to 10 mm, then 0.3 up to the top at 20 mm
const PROFILE = [0, 0.25, 0.25, 0.1, 10, 0.1, 20, 0.3];

test('Layer height between the knots is linear', () => {
  assert.equal(heightAt(PROFILE, 5), 0.1);
  assert.ok(Math.abs(heightAt(PROFILE, 15) - 0.2) < 1e-9);
  assert.equal(heightAt(PROFILE, 30), 0.3);
});

test('Layer count: fine layers give more, uniform as Orca stacks them', () => {
  const n = layerCount(PROFILE, 20);
  assert.ok(n > 120 && n < 160, String(n));
  assert.equal(uniformCount(20, 0.25, 0.2), 100);
  assert.equal(layerCount([0, 0.25, 0.25, 0.2, 20, 0.2], 20), 100);
  assert.equal(layerCount([], 20), 0);
});

test('Span leaves the first layer out', () => {
  assert.deepEqual(span(PROFILE), [0.1, 0.3]);
});

test('Chart: z upwards, layer height to the right', () => {
  const { line, area } = chartPaths(PROFILE, 20, { min: 0.1, max: 0.3 }, 100, 50);
  assert.ok(line.startsWith('M0.0,49.4'), line); // 0.1 mm at 0.25 mm height: left, near the bottom
  assert.ok(line.endsWith('L100.0,0.0'), line); // 0.3 mm at the top: right, top
  assert.ok(area.endsWith('Z'));
  assert.deepEqual(chartPaths([], 20, { min: 0.1, max: 0.3 }, 100, 50), { line: '', area: '' });
});

test('Height ranges with their own layer height', () => {
  assert.equal(rangesWithHeight([{ settings: { sparse_infill_density: 50 } }]), false);
  assert.equal(rangesWithHeight([{ settings: { layer_height: 0.1 } }]), true);
});

test('Job: adaptive alone is enough for a source and is sent', async () => {
  const map = new Map([
    [0, { parts: [], ranges: [], adaptive: { quality: 0.3 } }],
    [1, { parts: [], ranges: [], adaptive: null }],
  ]);
  assert.deepEqual(await payload(THREE, map), { 0: { parts: [], ranges: [], adaptive: { quality: 0.3 } } });
  assert.notEqual(partsKey(map), '');
  assert.equal(partsKey(new Map([[0, { parts: [], ranges: [], adaptive: null }]])), '');
});
