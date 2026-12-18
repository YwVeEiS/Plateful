import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { unzipSync, strFromU8 } from 'three/examples/jsm/libs/fflate.module.js';
import { cutMesh, flipX, layout, write3mf } from './cut.js';

function flat(geo) {
  const g = geo.index ? geo.toNonIndexed() : geo;
  return new Float32Array(g.attributes.position.array);
}

function volume(pos) {
  let v = 0;
  for (let i = 0; i < pos.length; i += 9) {
    const [ax, ay, az, bx, by, bz, cx, cy, cz] = pos.slice(i, i + 9);
    v += (ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)) / 6;
  }
  return v;
}

test('Cube: volume stays, both parts closed', () => {
  const g = new THREE.BoxGeometry(20, 20, 20);
  g.translate(0, 0, 10);
  const pos = flat(g);
  const r = cutMesh(THREE, pos, 7);
  assert.equal(r.rings, 1);
  assert.equal(r.open, 0);
  assert.ok(Math.abs(volume(r.lower) - 20 * 20 * 7) < 1e-2, `unten ${volume(r.lower)}`);
  assert.ok(Math.abs(volume(r.upper) - 20 * 20 * 13) < 1e-2, `oben ${volume(r.upper)}`);
});

test('Tube with hole: the cap has a hole', () => {
  const shape = new THREE.Shape().absarc(0, 0, 10, 0, Math.PI * 2, false);
  shape.holes.push(new THREE.Path().absarc(0, 0, 6, 0, Math.PI * 2, true));
  const g = new THREE.ExtrudeGeometry(shape, { depth: 30, bevelEnabled: false, curveSegments: 32 });
  const pos = flat(g);
  const full = volume(pos);
  const r = cutMesh(THREE, pos, 12);
  assert.equal(r.rings, 2);
  assert.ok(Math.abs(volume(r.lower) + volume(r.upper) - full) < (0.05 * Math.abs(full)) / 100 + 0.05);
  assert.ok(Math.abs(volume(r.lower) - (full * 12) / 30) < 1);
});

test('Flip, arrange and write 3MF', () => {
  const g = new THREE.BoxGeometry(10, 10, 10);
  g.translate(50, 50, 5);
  const r = cutMesh(THREE, flat(g), 4);
  const parts = layout(
    [
      { name: 'Unten', pos: r.lower },
      { name: 'Oben', pos: flipX(r.upper) },
    ],
    256,
  );
  assert.ok(volume(parts[1].pos) > 0, 'flipped, the mesh stays outward-positive');
  assert.ok(parts[0].m[9] < parts[1].m[9]);
  const zip = unzipSync(write3mf(parts));
  const xml = strFromU8(zip['3D/3dmodel.model']);
  assert.equal((xml.match(/<object /g) || []).length, 2);
  assert.equal((xml.match(/<item /g) || []).length, 2);
});
