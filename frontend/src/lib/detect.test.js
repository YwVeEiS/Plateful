import { test } from 'node:test';
import assert from 'node:assert/strict';
import { analyze, markTriangles } from './detect.js';

// closed box, faces pointing outwards
function box(x0, y0, z0, x1, y1, z1) {
  const v = [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0], [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]];
  const f = [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]];
  return f.flatMap((t) => t.flatMap((i) => v[i]));
}

// prism along y with the cross-section polygon (x, z) given counter-clockwise seen from -y
function prism(poly, y0, y1) {
  const out = [];
  const n = poly.length;
  for (let i = 1; i + 1 < n; i++) {
    const [a, b, c] = [poly[0], poly[i], poly[i + 1]];
    out.push(a[0], y0, a[1], b[0], y0, b[1], c[0], y0, c[1]);
    out.push(a[0], y1, a[1], c[0], y1, c[1], b[0], y1, b[1]);
  }
  for (let i = 0; i < n; i++) {
    const a = poly[i], b = poly[(i + 1) % n];
    out.push(a[0], y0, a[1], a[0], y1, a[1], b[0], y1, b[1]);
    out.push(a[0], y0, a[1], b[0], y1, b[1], b[0], y0, b[1]);
  }
  return out;
}

const mesh = (...parts) => new Float32Array(parts.flat());

test('cube needs nothing', () => {
  const r = analyze(mesh(box(0, 0, 0, 20, 20, 20)));
  assert.equal(r.supports, 'off');
  assert.equal(r.adhesion, 'auto');
  assert.ok(Math.abs(r.footprint - 400) < 40);
});

test('T shape: the arms need support from the bed', () => {
  const r = analyze(mesh(box(-5, -5, 0, 5, 5, 20), box(-30, -5, 20, 30, 5, 25)));
  assert.equal(r.supports, 'auto');
  assert.ok(r.overhang > 300, `overhang ${r.overhang}`);
  assert.equal(r.regions.length, 2);
});

test('45° ramp prints without support, 70° does not', () => {
  // seen from -y: counter-clockwise (x, z)
  const ramp45 = prism([[0, 0], [10, 0], [30, 20], [20, 20]], 0, 20);
  assert.equal(analyze(mesh(ramp45)).supports, 'off');
  const ramp70 = prism([[0, 0], [10, 0], [37.5, 10], [27.5, 10]], 0, 20);
  assert.equal(analyze(mesh(ramp70)).supports, 'auto');
});

test('short bridge is fine, long one is not', () => {
  const short = analyze(mesh(box(0, 0, 0, 5, 10, 10), box(13, 0, 0, 18, 10, 10), box(0, 0, 10, 18, 10, 13)));
  assert.equal(short.supports, 'off');
  const long = analyze(mesh(box(0, 0, 0, 5, 10, 10), box(45, 0, 0, 50, 10, 10), box(0, 0, 10, 50, 10, 13)));
  assert.equal(long.supports, 'auto');
});

test('overhang above the model needs supports everywhere', () => {
  // L shelf whose arm sits above the base plate: supports would stand on the model
  const r = analyze(mesh(box(0, 0, 0, 40, 20, 3), box(0, 0, 3, 5, 20, 25), box(5, 0, 20, 40, 20, 25)));
  assert.equal(r.supports, 'everywhere');
});

test('tall thin tower gets a brim', () => {
  const r = analyze(mesh(box(0, 0, 0, 6, 6, 60)));
  assert.equal(r.adhesion, 'on');
});

test('marks the downward faces of the overhang', () => {
  const pos = mesh(box(-5, -5, 0, 5, 5, 20), box(-30, -5, 20, 30, 5, 25));
  const tri = markTriangles(pos, analyze(pos));
  assert.ok(tri.length >= 2);
  for (const t of tri) assert.ok(pos[t * 9 + 2] === 20 && pos[t * 9 + 5] === 20 && pos[t * 9 + 8] === 20);
});

test('best orientation lays the T on its side, keeps a cube as it is', async () => {
  const { bestOrientation } = await import('./detect.js');
  const t = mesh(box(-5, -5, 0, 5, 5, 20), box(-30, -5, 20, 30, 5, 25));
  const b = bestOrientation(t);
  assert.ok(b && b.overhang < b.before, JSON.stringify(b));
  assert.equal(b.overhang, 0);
  assert.equal(bestOrientation(mesh(box(0, 0, 0, 20, 20, 20))), null);
});
