import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { findHoles, holesAlong, isKnown, ringWidth } from './holes.js';

function flat(geo) {
  const g = geo.index ? geo.toNonIndexed() : geo;
  return new Float32Array(g.attributes.position.array);
}

function join(...arrs) {
  const out = new Float32Array(arrs.reduce((n, a) => n + a.length, 0));
  let o = 0;
  for (const a of arrs) {
    out.set(a, o);
    o += a.length;
  }
  return out;
}

// block w × d × h (bottom on z = 0) with round through holes [{x, y, r}] along Z
function plate(w, d, h, holes, seg = 32) {
  const s = new THREE.Shape();
  s.moveTo(-w / 2, -d / 2)
    .lineTo(w / 2, -d / 2)
    .lineTo(w / 2, d / 2)
    .lineTo(-w / 2, d / 2)
    .closePath();
  for (const { x, y, r, sides } of holes) {
    const p = new THREE.Path();
    if (sides) {
      for (let i = 0; i < sides; i++) {
        const a = (-i / sides) * Math.PI * 2;
        const f = i ? 'lineTo' : 'moveTo';
        p[f](x + r * Math.cos(a), y + r * Math.sin(a));
      }
      p.closePath();
    } else p.absarc(x, y, r, 0, Math.PI * 2, true);
    s.holes.push(p);
  }
  return new THREE.ExtrudeGeometry(s, { depth: h, bevelEnabled: false, curveSegments: seg });
}

const near = (a, b, tol = 0.1) => Math.abs(a - b) <= tol;

test('Cube with a bore: one hole, through the full height', () => {
  const pos = flat(plate(20, 20, 20, [{ x: 0, y: 0, r: 2.5 }]));
  const hs = findHoles(pos);
  assert.equal(hs.length, 1, JSON.stringify(hs));
  const [h] = hs;
  assert.equal(h.axis, 'z');
  assert.ok(near(h.center[0], 0) && near(h.center[1], 0) && near(h.center[2], 10), JSON.stringify(h));
  assert.ok(near(h.d, 5, 0.1), String(h.d));
  assert.ok(near(h.size[2], 20, 0.01), 'through: the ring spans the whole object');
  // ring width: half the diameter, at least 3 mm → outer Ø 5 + 2·3
  assert.ok(near(h.size[0], 11, 0.1), String(h.size[0]));
});

test('Plate with several holes; slot, tiny hole and big cut-out are left out', () => {
  const g = plate(120, 60, 4, [
    { x: -45, y: -15, r: 1.7 }, // M3
    { x: -45, y: 15, r: 2.2 }, // insert M3
    { x: -25, y: 0, r: 4.1 }, // M8
    { x: 0, y: 0, r: 11 }, // 608 bearing seat Ø 22
    { x: 25, y: 15, r: 0.6 }, // Ø 1.2: too small
    { x: 25, y: -15, r: 3.5, sides: 6 }, // nut trap (hexagon)
  ]);
  const slot = new THREE.Shape();
  // a second body: plate with a slot 3 × 20 and a big square window, next to the first
  slot.moveTo(-30, -30).lineTo(30, -30).lineTo(30, 30).lineTo(-30, 30).closePath();
  const sl = new THREE.Path();
  sl.moveTo(-20, -10).lineTo(-20, 10).lineTo(-17, 10).lineTo(-17, -10).closePath();
  const win = new THREE.Path();
  win.moveTo(0, -15).lineTo(0, 15).lineTo(25, 15).lineTo(25, -15).closePath();
  slot.holes.push(sl, win);
  const g2 = new THREE.ExtrudeGeometry(slot, { depth: 4, bevelEnabled: false });
  g2.translate(0, 100, 0);
  const hs = findHoles(join(flat(g), flat(g2)));
  const ds = hs.map((h) => h.d).sort((a, b) => a - b);
  assert.equal(hs.length, 5, JSON.stringify(hs));
  assert.ok(hs.every((h) => h.axis === 'z' && h.center[1] < 50));
  assert.ok(near(ds[0], 3.4, 0.1) && near(ds[1], 4.4, 0.1) && near(ds[4], 22, 0.15), JSON.stringify(ds));
  const big = hs.find((h) => h.d > 20);
  assert.ok(near(big.size[0], 22 + 2 * 6, 0.2), 'ring width at most 6 mm');
});

test('Blind hole from the top: only its depth plus a little below', () => {
  const block = flat(plate(20, 20, 6, [])); // solid bottom 0 … 6
  const top = plate(20, 20, 8, [{ x: 3, y: -2, r: 2.3 }]);
  top.translate(0, 0, 6); // 6 … 14 with the hole (insert hole 8 mm deep)
  const hs = findHoles(join(block, flat(top)));
  assert.equal(hs.length, 1, JSON.stringify(hs));
  const [h] = hs;
  const lo = h.center[2] - h.size[2] / 2;
  const hi = h.center[2] + h.size[2] / 2;
  assert.ok(near(hi, 14, 0.01), `top ${hi}`);
  assert.ok(lo > 4 && lo < 6, `bottom ${lo}: just under the floor of the hole`);
  assert.ok(near(h.center[0], 3) && near(h.center[1], -2));
});

test('Part without a hole: nothing found', () => {
  assert.deepEqual(findHoles(flat(new THREE.BoxGeometry(30, 20, 10))), []);
  const ball = new THREE.SphereGeometry(10, 32, 16);
  assert.deepEqual(findHoles(flat(ball)), []);
  // a round peg standing on a plate is not a hole
  const peg = new THREE.CylinderGeometry(3, 3, 10, 32);
  peg.rotateX(Math.PI / 2);
  peg.translate(0, 0, 9);
  assert.deepEqual(findHoles(join(flat(plate(30, 30, 4, [])), flat(peg))), []);
});

test('Horizontal hole along X, found only with sideways', () => {
  const g = plate(30, 16, 20, [{ x: 0, y: 2, r: 2 }]); // bore along Z ...
  g.rotateY(Math.PI / 2); // ... turned so it runs along X; block now x 0 … 20
  const pos = flat(g);
  assert.deepEqual(findHoles(pos, { sideways: false }), []);
  const hs = findHoles(pos);
  assert.equal(hs.length, 1, JSON.stringify(hs));
  assert.equal(hs[0].axis, 'x');
  assert.ok(near(hs[0].size[2], 20, 0.01));
  assert.ok(near(hs[0].center[0], 10) && near(hs[0].center[1], 2), JSON.stringify(hs[0]));
});

test('Counterbore stays one hole', () => {
  const lower = plate(20, 20, 6, [{ x: 0, y: 0, r: 1.7 }]);
  const upper = plate(20, 20, 3, [{ x: 0, y: 0, r: 3 }]);
  upper.translate(0, 0, 6);
  const hs = holesAlong(join(flat(lower), flat(upper)), 'z');
  assert.equal(hs.length, 1, JSON.stringify(hs));
  assert.ok(near(hs[0].rMax, 3, 0.05));
});

test('Known holes are not reinforced twice', () => {
  const pos = flat(plate(20, 20, 10, [{ x: 4, y: 4, r: 2 }]));
  const [h] = findHoles(pos);
  const len = h.size[2];
  assert.ok(isKnown(h, [{ center: [...h.center], dir: [0, 0, -1], len }]));
  // ends moved (e.g. after scaling): centre shifted along the axis, still the same hole
  assert.ok(isKnown(h, [{ center: [h.center[0], h.center[1], h.center[2] + 2], dir: [0, 0, 1], len: len - 3 }]));
  assert.ok(!isKnown(h, [{ center: [...h.center], dir: [1, 0, 0], len }]), 'other axis');
  assert.ok(!isKnown(h, [{ center: [h.center[0] + 3, h.center[1], h.center[2]], dir: [0, 0, 1], len }]), 'elsewhere');
  assert.ok(!isKnown(h, [{ center: [h.center[0], h.center[1], h.center[2] + 20], dir: [0, 0, 1], len: 4 }]), 'above');
});

test('Ring width grows with the hole', () => {
  assert.equal(ringWidth(3), 3);
  assert.equal(ringWidth(9), 4.5);
  assert.equal(ringWidth(22), 6);
});

test('Open end below a taller part: the ring stops at the surface', () => {
  const thin = plate(40, 20, 5, [{ x: -10, y: 0, r: 1.7 }]);
  const tower = new THREE.BoxGeometry(10, 10, 25);
  tower.translate(12, 0, 17.5); // stands on the plate, object 30 mm tall
  const hs = findHoles(join(flat(thin), flat(tower)));
  assert.equal(hs.length, 1, JSON.stringify(hs));
  const top = hs[0].center[2] + hs[0].size[2] / 2;
  assert.ok(top > 4.9 && top < 5.4, `top ${top}: no extra millimetre into the air`);
  assert.ok(near(hs[0].center[2] - hs[0].size[2] / 2, 0, 0.01));
});
