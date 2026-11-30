import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { clampBottom, partGeometry, payload, maxExtruder, partsKey } from './parts.js';

const base = new THREE.Matrix4().toArray();

test('Zylinder in Objekt-Koordinaten, Versatz und Drehung', async () => {
  const p = { kind: 'negative', shape: 'cylinder', size: [4, 4, 10], off: [5, 0, 1], rot: 90, base };
  const g = await partGeometry(THREE, p);
  g.computeBoundingBox();
  const b = g.boundingBox;
  assert.ok(Math.abs(b.min.z + 4) < 1e-6 && Math.abs(b.max.z - 6) < 1e-6);
  assert.ok(Math.abs((b.min.x + b.max.x) / 2 - 5) < 1e-6);
});

test('Teil unter der Unterseite wird abgeschnitten', () => {
  const g = new THREE.BoxGeometry(2, 2, 10).toNonIndexed(); // z −5 … 5
  // Objekt liegt um Z gedreht und 3 mm angehoben auf dem Bett (Teil z −2 … 8)
  const m = new THREE.Matrix4().makeTranslation(0, 0, 3).multiply(new THREE.Matrix4().makeRotationZ(Math.PI / 2));
  clampBottom(THREE, g, { m, bottom: 1 });
  const v = new THREE.Vector3();
  let min = Infinity;
  for (let i = 0; i < g.attributes.position.count; i++) min = Math.min(min, v.fromBufferAttribute(g.attributes.position, i).applyMatrix4(m).z);
  assert.ok(Math.abs(min - 1) < 1e-6, String(min));
});

test('Auftrag: nur Quellen mit Inhalt, Einstellungen je Art', async () => {
  const map = new Map([
    [0, { parts: [{ kind: 'modifier', shape: 'box', size: [5, 5, 5], off: [0, 0, 0], base, settings: { sparse_infill_density: 80, wall_loops: null } },
      { kind: 'part', shape: 'sphere', size: [3, 3, 3], off: [0, 0, 5], base, settings: { extruder: 3, sparse_infill_density: 5 } },
      { kind: 'negative', shape: 'box', size: [1, 1, 1], off: [0, 0, 0], base, settings: { extruder: 9 } }],
    ranges: [{ min_z: 2, max_z: 4, settings: { layer_height: 0.1, extruder: 2 } }] }],
    [1, { parts: [], ranges: [] }],
  ]);
  const out = await payload(THREE, map);
  assert.deepEqual(Object.keys(out), ['0']);
  assert.deepEqual(out['0'].parts.map((p) => p.settings), [{ sparse_infill_density: 80 }, { extruder: 3 }, {}]);
  assert.equal(typeof out['0'].parts[0].mesh, 'string');
  assert.equal(maxExtruder(map), 3);
  assert.equal(partsKey(new Map([[1, { parts: [], ranges: [] }]])), '');
  assert.equal(await payload(THREE, new Map()), null);
});
