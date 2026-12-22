import { test } from 'node:test';
import assert from 'node:assert/strict';
import { analyze, markTriangles, smartLimits, ANGLE, BRIDGE, MAX_ANGLE } from './detect.js';

// closed box, faces pointing outwards
function box(x0, y0, z0, x1, y1, z1) {
  const v = [
    [x0, y0, z0],
    [x1, y0, z0],
    [x1, y1, z0],
    [x0, y1, z0],
    [x0, y0, z1],
    [x1, y0, z1],
    [x1, y1, z1],
    [x0, y1, z1],
  ];
  const f = [
    [0, 2, 1],
    [0, 3, 2],
    [4, 5, 6],
    [4, 6, 7],
    [0, 1, 5],
    [0, 5, 4],
    [1, 2, 6],
    [1, 6, 5],
    [2, 3, 7],
    [2, 7, 6],
    [3, 0, 4],
    [3, 4, 7],
  ];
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
    const a = poly[i],
      b = poly[(i + 1) % n];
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
  const ramp45 = prism(
    [
      [0, 0],
      [10, 0],
      [30, 20],
      [20, 20],
    ],
    0,
    20,
  );
  assert.equal(analyze(mesh(ramp45)).supports, 'off');
  const ramp70 = prism(
    [
      [0, 0],
      [10, 0],
      [37.5, 10],
      [27.5, 10],
    ],
    0,
    20,
  );
  assert.equal(analyze(mesh(ramp70)).supports, 'auto');
});

test('short bridge is fine, long one is not', () => {
  const short = analyze(mesh(box(0, 0, 0, 5, 10, 10), box(13, 0, 0, 18, 10, 10), box(0, 0, 10, 18, 10, 13)));
  assert.equal(short.supports, 'off');
  const long = analyze(mesh(box(0, 0, 0, 5, 10, 10), box(45, 0, 0, 50, 10, 10), box(0, 0, 10, 50, 10, 13)));
  assert.equal(long.supports, 'auto');
});

test("measured limits (K3): 60° ramp and 30 mm bridge need nothing with the printer's limits", () => {
  // 60° from vertical over 10 mm height: past the fixed 55°, within a measured 65°
  const ramp60 = mesh(
    prism(
      [
        [0, 0],
        [10, 0],
        [10 + 10 * Math.tan(Math.PI / 3), 10],
        [10 * Math.tan(Math.PI / 3), 10],
      ],
      0,
      20,
    ),
  );
  assert.equal(analyze(ramp60).supports, 'auto');
  assert.equal(analyze(ramp60, smartLimits({ overhang_angle: 65, bridge_length: 20 })).supports, 'off');
  const bridge30 = mesh(box(0, 0, 0, 5, 10, 10), box(35, 0, 0, 40, 10, 10), box(0, 0, 10, 40, 10, 13));
  assert.equal(analyze(bridge30).supports, 'auto');
  assert.equal(analyze(bridge30, smartLimits({ overhang_angle: 55, bridge_length: 40 })).supports, 'off');
  // a cautious printer: a 45° ramp needs support with 40°
  const ramp45 = mesh(
    prism(
      [
        [0, 0],
        [10, 0],
        [30, 20],
        [20, 20],
      ],
      0,
      20,
    ),
  );
  assert.equal(analyze(ramp45, smartLimits({ overhang_angle: 40, bridge_length: 10 })).supports, 'auto');
});

test('smartLimits: fixed without a measurement, the angle at most 65°', () => {
  assert.deepEqual(smartLimits(null), { angle: ANGLE, bridge: BRIDGE, measured: false });
  assert.deepEqual(smartLimits({ overhang_angle: 50, bridge_length: 30 }), { angle: 50, bridge: 30, measured: true });
  assert.equal(smartLimits({ overhang_angle: 70, bridge_length: 30 }).angle, MAX_ANGLE);
  assert.equal(MAX_ANGLE, 65);
  assert.deepEqual(smartLimits({ overhang_angle: 'x', bridge_length: -1 }), {
    angle: ANGLE,
    bridge: BRIDGE,
    measured: false,
  });
  assert.equal(smartLimits({ overhang_angle: 10, bridge_length: 500 }).angle, 30);
  assert.equal(smartLimits({ overhang_angle: 10, bridge_length: 500 }).bridge, 50);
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

// --- Automatic orientation (Feature 7) ---

// where the vector (0, 0, 1) of the model points after the rotation (rows)
const up = (r) => [r[2], r[5], r[8]];

test('orientation: a cube stays, also when asked by the button', async () => {
  const { bestOrientation } = await import('./detect.js');
  const cube = mesh(box(0, 0, 0, 20, 20, 20));
  assert.equal(bestOrientation(cube), null);
  assert.equal(bestOrientation(cube, { strict: false }), null);
});

test('orientation: the T is turned so the arms need nothing', async () => {
  const { bestOrientation, analyze } = await import('./detect.js');
  const t = mesh(box(-5, -5, 0, 5, 5, 20), box(-30, -5, 20, 30, 5, 25));
  const b = bestOrientation(t);
  assert.ok(b && b.before > 300, JSON.stringify(b));
  assert.equal(b.overhang, 0);
  const r = b.rotation;
  const turned = new Float32Array(t.length);
  for (let i = 0; i < t.length; i += 3) {
    for (let k = 0; k < 3; k++) turned[i + k] = r[3 * k] * t[i] + r[3 * k + 1] * t[i + 1] + r[3 * k + 2] * t[i + 2];
  }
  assert.equal(analyze(turned).supports, 'off');
});

test('orientation: a mushroom goes on its flat cap, not on its side', async () => {
  const { bestOrientation } = await import('./detect.js');
  // stem 8 × 8 × 30, flat cap 40 × 40 × 8 on top
  const m = mesh(box(-4, -4, 0, 4, 4, 30), box(-20, -20, 30, 20, 20, 38));
  const b = bestOrientation(m);
  assert.ok(b, 'turned');
  assert.equal(b.overhang, 0);
  assert.ok(up(b.rotation)[2] < -0.99, `up ${up(b.rotation)}`); // upside down, the stem points up
});

test('orientation: a thin standing plate is laid flat (it would tip over)', async () => {
  const { bestOrientation, steadiness } = await import('./detect.js');
  const plate = mesh(box(0, 0, 0, 60, 3, 40));
  assert.ok(steadiness(plate, [30, 1.5, 20]) < 0.1);
  const b = bestOrientation(plate);
  assert.ok(b && b.steadier, JSON.stringify(b));
  assert.ok(Math.abs(up(b.rotation)[2]) < 0.01); // the 40 mm now lie on the bed
  assert.ok(Math.abs(up(b.rotation)[0]) > 0.99 || Math.abs(up(b.rotation)[1]) > 0.99);
});

test('orientation: steadiness sees a centre of mass beyond the contact area', async () => {
  const { steadiness } = await import('./detect.js');
  const foot = mesh(box(0, 0, 0, 10, 10, 2));
  assert.ok(steadiness(foot, [5, 5, 1]) > 1);
  assert.ok(steadiness(foot, [15, 5, 20]) < 0);
});

test('orientation: several objects, each on its own', async () => {
  const { orientAll } = await import('./detect.js');
  const t = mesh(box(-5, -5, 0, 5, 5, 20), box(-30, -5, 20, 30, 5, 25));
  const cube = mesh(box(0, 0, 0, 20, 20, 20));
  const res = orientAll([t, cube, t], { budget: 5000 });
  assert.equal(res.length, 3);
  assert.ok(res[0] && res[0].overhang === 0);
  assert.equal(res[1], null);
  assert.deepEqual(res[2].rotation, res[0].rotation);
});

// UV sphere with a flat cut at the bottom, about n × n × 2 triangles
function sphere(n, r = 30) {
  const v = (i, j) => {
    const th = (Math.PI * i) / n,
      ph = (2 * Math.PI * j) / n;
    return [r * Math.sin(th) * Math.cos(ph), r * Math.sin(th) * Math.sin(ph), r * Math.cos(th)];
  };
  const out = new Float32Array(n * n * 18);
  let o = 0;
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      const a = v(i, j),
        b = v(i + 1, j),
        c = v(i + 1, j + 1),
        d = v(i, j + 1);
      for (const p of [a, b, c, a, c, d]) {
        out.set(p, o);
        o += 3;
      }
    }
  }
  return out;
}

test('orientation: 500k triangles finish within the time budget', async () => {
  const { orientAll } = await import('./detect.js');
  const pos = sphere(500); // 500 000 triangles
  assert.equal(pos.length / 9, 500000);
  const t0 = performance.now();
  orientAll([pos], { budget: 1500, strict: false });
  const ms = performance.now() - t0;
  assert.ok(ms < 2500, `${Math.round(ms)} ms`); // budget + one candidate that was already running
});
