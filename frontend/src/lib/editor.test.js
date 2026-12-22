// Editor: "Fit to bed" (factor and placement), run with a real Three.js scene without a screen.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as THREE from 'three';
import { createEditor, fitFactor } from './editor.js';

test('fitFactor: passt schon → 1', () => {
  assert.equal(fitFactor({ w: 100, d: 50, h: 30 }, 256, 4), 1);
});

test('fitFactor: breiteste Seite begrenzt', () => {
  // 248 mm room, 496 mm wide → exactly half
  assert.equal(fitFactor({ w: 496, d: 100, h: 100 }, 256, 4), 0.5);
});

test('fitFactor: Höhe begrenzt (ohne Rand oben)', () => {
  assert.equal(fitFactor({ w: 10, d: 10, h: 512 }, 256, 4), 0.5);
  assert.equal(fitFactor({ w: 10, d: 10, h: 400 }, 270, 4, 200), 0.5);
});

test('fitFactor: abgerundet, nie knapp drüber', () => {
  const f = fitFactor({ w: 300, d: 10, h: 10 }, 256, 4);
  assert.ok(f * 300 <= 248, `${f}`);
  assert.ok(f > 0.82 && f < 0.83);
});

test('fitFactor: ungültige Maße', () => {
  assert.equal(fitFactor({ w: 0, d: 10, h: 10 }, 256), null);
  assert.equal(fitFactor({ w: 10, d: 10, h: 10 }, 6, 4), null);
});

function editorWith(sizes, bed = 256, at = null) {
  const root = new THREE.Group();
  root.rotation.x = -Math.PI / 2;
  root.updateMatrixWorld(true);
  const sources = sizes.map(([w, d, h], i) => {
    const geo = new THREE.BoxGeometry(w, d, h);
    geo.translate(0, 0, h / 2);
    return { src: i, object: new THREE.Mesh(geo) };
  });
  const initial = sizes.map((_, i) => ({
    src: i,
    m: new THREE.Matrix4().makeTranslation(...(at?.[i] ?? [bed / 2 + i * 20, bed / 2]), 0),
  }));
  const events = [];
  const dom = {
    addEventListener() {},
    removeEventListener() {},
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 1, height: 1 }),
  };
  const ed = createEditor(THREE, {
    root,
    bed,
    camera: new THREE.PerspectiveCamera(),
    dom,
    controls: {},
    sources,
    initial,
    onchange: (e) => events.push(e),
  });
  return { ed, events };
}

test('fitToBed: zu großes Objekt wird verkleinert und mittig gestellt', () => {
  const { ed, events } = editorWith([[400, 200, 50]]);
  assert.equal(ed.outside(), true);
  const f = ed.fitToBed(4);
  assert.equal(f, 0.62); // 248 / 400
  assert.equal(ed.outside(), false);
  const b = ed.bounds();
  assert.ok(Math.abs((b.min.x + b.max.x) / 2 - 128) < 1e-6);
  assert.ok(Math.abs((b.min.y + b.max.y) / 2 - 128) < 1e-6);
  assert.ok(Math.abs(b.min.z) < 1e-6, 'liegt auf dem Bett');
  assert.ok(Math.abs(b.max.x - b.min.x - 248) < 1e-6);
  const last = events.at(-1);
  assert.equal(last.outside, false);
  assert.ok(last.edit, 'Änderung gemeldet');
  assert.equal(last.info.canUndo, true);
});

test('fitToBed: passt schon und liegt drauf → nichts ändern', () => {
  const { ed, events } = editorWith([[50, 50, 50]]);
  assert.equal(ed.fitToBed(4), 1);
  assert.equal(events.length, 0);
});

test('fitToBed: ein Schritt rückgängig', () => {
  const { ed } = editorWith([[400, 200, 50]]);
  ed.fitToBed();
  ed.undo();
  assert.equal(ed.outside(), true);
  assert.equal(ed.state().info.canUndo, false);
});

test('fitToBed: mehrere Objekte ohne Auswahl', () => {
  const { ed } = editorWith([
    [300, 40, 20],
    [30, 30, 30],
  ]);
  const f = ed.fitToBed(4);
  assert.ok(f < 1);
  assert.equal(ed.outside(), false);
  ed.undo();
  assert.equal(ed.outside(), true, 'ein Rückgängig-Schritt für alles');
});

// half turn about x (upside down)
const FLIP = [1, 0, 0, 0, -1, 0, 0, 0, -1];
// quarter turn about y: the model's z axis points along x
const SIDE = [0, 0, 1, 0, 1, 0, -1, 0, 0];

test('turn: dreht ums untere Zentrum, liegt danach auf dem Bett, ein Schritt rückgängig', () => {
  const { ed } = editorWith([[10, 20, 40]]);
  assert.equal(ed.turn([{ index: 0, r: SIDE }]), true);
  const b = ed.bounds();
  assert.ok(Math.abs(b.max.x - b.min.x - 40) < 1e-6);
  assert.ok(Math.abs(b.max.z - b.min.z - 10) < 1e-6);
  assert.ok(Math.abs(b.min.z) < 1e-6, 'liegt auf dem Bett');
  assert.ok(Math.abs((b.min.x + b.max.x) / 2 - 128) < 1e-6, 'bleibt an seinem Platz');
  ed.undo();
  const u = ed.bounds();
  assert.ok(Math.abs(u.max.z - u.min.z - 40) < 1e-6);
  assert.equal(ed.state().info.canUndo, false);
});

test('turn: nichts zu tun → kein Rückgängig-Schritt', () => {
  const { ed } = editorWith([[10, 10, 10]]);
  assert.equal(ed.turn([{ index: 0, r: null }]), false);
  assert.equal(ed.state().info.canUndo, false);
});

test('turn: überlappen sich Objekte danach, wird neu angeordnet', () => {
  const { ed } = editorWith([
    [10, 10, 60],
    [10, 10, 10],
  ]); // 20 mm apart
  assert.deepEqual(ed.targetIndices(), [0, 1]);
  ed.turn([
    { index: 0, r: SIDE },
    { index: 1, r: FLIP },
  ]);
  const [a, c] = ed.objects().map((o) => new THREE.Box3().setFromObject(o));
  // compare in the bed frame: both objects share the root, so x/y overlap in world space means overlap on the bed
  const overlap = a.min.x < c.max.x && a.max.x > c.min.x && a.min.z < c.max.z && a.max.z > c.min.z;
  assert.equal(overlap, false);
  ed.undo();
  assert.equal(ed.state().info.canUndo, false);
});

test('centerSingle: ein Objekt neben der Mitte → mittig, ein Schritt rückgängig', () => {
  const { ed, events } = editorWith([[30, 20, 10]], 256, [[40, 200]]);
  assert.equal(ed.centerSingle(), true);
  const b = ed.bounds();
  assert.ok(Math.abs((b.min.x + b.max.x) / 2 - 128) < 1e-6);
  assert.ok(Math.abs((b.min.y + b.max.y) / 2 - 128) < 1e-6);
  assert.ok(Math.abs(b.min.z) < 1e-6, 'bleibt auf dem Bett');
  assert.ok(events.at(-1).edit, 'zählt als Änderung (wird so gedruckt)');
  ed.undo();
  const u = ed.bounds();
  assert.ok(Math.abs((u.min.x + u.max.x) / 2 - 40) < 1e-6);
});

test('centerSingle: schon mittig → nichts, kein Rückgängig-Schritt', () => {
  const { ed } = editorWith([[30, 20, 10]]);
  assert.equal(ed.centerSingle(), false);
  assert.equal(ed.state().info.canUndo, false);
});

test('centerSingle: mehrere Objekte bleiben, wie sie sind', () => {
  const { ed } = editorWith(
    [
      [10, 10, 10],
      [10, 10, 10],
    ],
    256,
    [
      [30, 30],
      [60, 30],
    ],
  );
  assert.equal(ed.centerSingle(), false);
  assert.ok(Math.abs(ed.bounds().min.x - 25) < 1e-6);
});

test('Löcher verstärken: Ring sitzt am Loch, auch gedreht; zweimal drücken legt nichts doppelt an', async () => {
  const { trianglesOf } = await import('./cut.js');
  const { findHoles } = await import('./holes.js');
  const { partGeometry } = await import('./parts.js');
  const root = new THREE.Group();
  root.rotation.x = -Math.PI / 2;
  root.updateMatrixWorld(true);
  // block 30 × 20 × 10 with a vertical hole at x = 8 and a horizontal one along X at y = 4, z = 5
  const s = new THREE.Shape();
  s.moveTo(-15, -10).lineTo(15, -10).lineTo(15, 10).lineTo(-15, 10).closePath();
  s.holes.push(new THREE.Path().absarc(8, 0, 2, 0, Math.PI * 2, true));
  const geo = new THREE.ExtrudeGeometry(s, { depth: 10, bevelEnabled: false, curveSegments: 32 });
  const side = new THREE.Shape(); // second block next to it (x 20 … 40), hole along X
  side.moveTo(-10, 0).lineTo(10, 0).lineTo(10, 10).lineTo(-10, 10).closePath();
  side.holes.push(new THREE.Path().absarc(4, 5, 1.5, 0, Math.PI * 2, true));
  const sg = new THREE.ExtrudeGeometry(side, { depth: 20, bevelEnabled: false, curveSegments: 32 });
  sg.rotateX(Math.PI / 2)
    .rotateZ(-Math.PI / 2)
    .translate(40, 0, 0); // shape (x, y) → bed (y, z), extruded along X: x 20 … 40
  const obj = new THREE.Group();
  obj.add(new THREE.Mesh(geo), new THREE.Mesh(sg));
  const dom = {
    addEventListener() {},
    removeEventListener() {},
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 1, height: 1 }),
  };
  // placed on the bed turned by 90° about Z
  const m = new THREE.Matrix4().makeTranslation(100, 120, 0).multiply(new THREE.Matrix4().makeRotationZ(Math.PI / 2));
  const ed = createEditor(THREE, {
    root,
    bed: 256,
    camera: new THREE.PerspectiveCamera(),
    dom,
    controls: {},
    sources: [{ src: 0, object: obj }],
    initial: [{ src: 0, m }],
  });
  const target = ed.partsObject();
  const holes = findHoles(trianglesOf(THREE, target, root));
  assert.equal(holes.length, 2, JSON.stringify(holes));
  const r = ed.addHoleRings(holes, (h) => `Ø ${h.d}`);
  assert.deepEqual(r, { found: 2, added: 2, known: 0, full: 0 });
  const parts = ed.partsTarget().parts;
  assert.equal(parts.length, 2);
  assert.deepEqual(parts[0].settings, { wall_loops: 6, sparse_infill_density: 100 });
  // the part geometry, placed like the object, is centred on each hole in bed coordinates
  for (const [k, h] of holes.entries()) {
    const g = await partGeometry(THREE, parts[k]);
    g.applyMatrix4(target.matrix);
    g.computeBoundingBox();
    const c = g.boundingBox.getCenter(new THREE.Vector3());
    const sz = g.boundingBox.getSize(new THREE.Vector3());
    assert.ok(c.distanceTo(new THREE.Vector3(...h.center)) < 0.01, `${h.axis}: ${c.toArray()} vs ${h.center}`);
    const along = { x: sz.x, y: sz.y, z: sz.z }[h.axis];
    assert.ok(Math.abs(along - h.size[2]) < 0.01, `${h.axis}: length ${along}`);
  }
  // pressed again: nothing new
  assert.deepEqual(ed.addHoleRings(findHoles(trianglesOf(THREE, target, root))), {
    found: 2,
    added: 0,
    known: 2,
    full: 0,
  });
  assert.equal(ed.partsTarget().parts.length, 2);
});
