// Reinforce holes: find bores in an object and put a ring modifier (more walls, full infill) around each.
// Input is triangles in bed coordinates (mm, Z up, 9 numbers per triangle, as lib/cut.js trianglesOf gives them).
// Per axis (Z, then X and Y of the bed) the mesh is cut at many heights; closed loops that lie inside another
// loop (odd nesting depth) are holes in that cross-section. Round ones in the size window are stacked over the
// heights into columns: one column = one hole, through or blind.

export const HOLE = {
  min: 2, // mm, equivalent diameter; smaller: not a screw hole
  max: 25, // mm; larger: a cut-out, not a bore (608 bearing seats with 22 mm still count)
  round: 0.85, // 4πA/P²: circle 1, teardrop ≈ 0.94, hexagon ≈ 0.91, square ≈ 0.79
};
export const RING = { min: 3, max: 6 }; // ring width: half the diameter, within these limits
export const RING_SETTINGS = { wall_loops: 6, sparse_infill_density: 100 }; // for screws and heat-set inserts
const BLIND_EXTRA = 1; // mm past the closed end of a blind hole (the floor under an insert)
const KEY = 1e4; // merge points to 0.1 µm

// axes: which bed coordinate is "up" (w) for the cut, and which two span the cross-section (u, v)
const AXES = {
  z: [0, 1, 2],
  x: [1, 2, 0],
  y: [0, 2, 1],
};

export function ringWidth(d) {
  return Math.min(RING.max, Math.max(RING.min, d / 2));
}

// intersection of edge a–b with w = h in (u, v); end points sorted so neighbouring triangles get the same point
function cross(pos, ia, ib, U, V, W, h) {
  for (const k of [U, V, W]) {
    if (pos[ia + k] !== pos[ib + k]) {
      if (pos[ia + k] > pos[ib + k]) [ia, ib] = [ib, ia];
      break;
    }
  }
  const t = (h - pos[ia + W]) / (pos[ib + W] - pos[ia + W]);
  return [pos[ia + U] + (pos[ib + U] - pos[ia + U]) * t, pos[ia + V] + (pos[ib + V] - pos[ia + V]) * t];
}

const keyOf = (p) => (Math.round(p[0] * KEY) + 5e6) * 1e7 + (Math.round(p[1] * KEY) + 5e6);

// closed loops from segments; open chains (leaky mesh) are dropped
function chain(segs) {
  const pts = new Map();
  const adj = new Map();
  const link = (a, b) => {
    const l = adj.get(a);
    if (l) l.push(b);
    else adj.set(a, [b]);
  };
  for (const [p, q] of segs) {
    const a = keyOf(p);
    const b = keyOf(q);
    if (a === b) continue;
    pts.set(a, p);
    pts.set(b, q);
    link(a, b);
    link(b, a);
  }
  const out = [];
  const take = (a, b) => {
    const l = adj.get(a);
    l.splice(l.indexOf(b), 1);
    const r = adj.get(b);
    r.splice(r.indexOf(a), 1);
  };
  for (const start of adj.keys()) {
    while (adj.get(start).length) {
      const ring = [pts.get(start)];
      let cur = start;
      let next = adj.get(start)[0];
      take(cur, next);
      while (next !== start) {
        ring.push(pts.get(next));
        cur = next;
        const cand = adj.get(cur);
        if (!cand.length) break;
        next = cand[0];
        take(cur, next);
      }
      if (next === start && ring.length >= 3) out.push(ring);
    }
  }
  return out;
}

function describe(r) {
  let a = 0;
  let cx = 0;
  let cy = 0;
  let per = 0;
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
    const [xi, yi] = r[i];
    const [xj, yj] = r[j];
    const c = xj * yi - xi * yj;
    a += c;
    cx += (xj + xi) * c;
    cy += (yj + yi) * c;
    per += Math.hypot(xi - xj, yi - yj);
    x0 = Math.min(x0, xi);
    y0 = Math.min(y0, yi);
    x1 = Math.max(x1, xi);
    y1 = Math.max(y1, yi);
  }
  a /= 2;
  const area = Math.abs(a);
  const c = area > 1e-12 ? [cx / (6 * a), cy / (6 * a)] : [(x0 + x1) / 2, (y0 + y1) / 2];
  let rMax = 0;
  for (const [x, y] of r) rMax = Math.max(rMax, Math.hypot(x - c[0], y - c[1]));
  return { ring: r, area, per, c, rMax, box: [x0, y0, x1, y1] };
}

function inside(pt, r) {
  const [x, y] = pt;
  let inn = false;
  for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
    const [xi, yi] = r[i];
    const [xj, yj] = r[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inn = !inn;
  }
  return inn;
}

// is (u, v) in material in this cross-section? (inside an odd number of loops)
function solidAt(pt, all) {
  let n = 0;
  for (const O of all) {
    const b = O.box;
    if (pt[0] < b[0] || pt[0] > b[2] || pt[1] < b[1] || pt[1] > b[3]) continue;
    if (inside(pt, O.ring)) n++;
  }
  return n % 2 === 1;
}

// holes of one cross-section that pass the filters: [{c, d, rMax}]
function holesIn(all, opts) {
  const out = [];
  for (const L of all) {
    const d = 2 * Math.sqrt(L.area / Math.PI);
    if (d < opts.min || d > opts.max) continue;
    if (L.per <= 0 || (4 * Math.PI * L.area) / (L.per * L.per) < opts.round) continue;
    const pt = L.ring[0];
    let depth = 0;
    for (const O of all) {
      if (O === L || O.area <= L.area) continue;
      const b = O.box;
      if (pt[0] < b[0] || pt[0] > b[2] || pt[1] < b[1] || pt[1] > b[3]) continue;
      if (inside(pt, O.ring)) depth++;
    }
    if (depth % 2 === 1) out.push({ c: L.c, d, rMax: L.rMax });
  }
  return out;
}

/** Holes along one axis. Returns [{axis, u, v, d, rMax, from, to, lo, hi}] (u, v, from, to in mm along the axis). */
export function holesAlong(pos, axis = 'z', opts = {}) {
  const o = { ...HOLE, ...opts };
  const [U, V, W] = AXES[axis];
  const n = Math.floor(pos.length / 9);
  if (!n) return [];
  const tmin = new Float64Array(n);
  const tmax = new Float64Array(n);
  let wmin = Infinity;
  let wmax = -Infinity;
  for (let t = 0; t < n; t++) {
    const a = pos[t * 9 + W];
    const b = pos[t * 9 + 3 + W];
    const c = pos[t * 9 + 6 + W];
    tmin[t] = Math.min(a, b, c);
    tmax[t] = Math.max(a, b, c);
    wmin = Math.min(wmin, tmin[t]);
    wmax = Math.max(wmax, tmax[t]);
  }
  const range = wmax - wmin;
  if (range < 0.5) return [];
  const step = o.step ?? Math.min(1, Math.max(0.3, range / 150));
  const levels = Math.max(1, Math.floor(range / step));
  const order = Array.from({ length: n }, (_, t) => t).sort((a, b) => tmin[a] - tmin[b]);

  let active = [];
  let next = 0;
  const cols = [];
  let open = [];
  let prev = null; // loops of the cut below
  for (let k = 0; k < levels; k++) {
    const h = wmin + (k + 0.5) * (range / levels) + 1.3e-5; // off the grid of typical vertex heights
    while (next < n && tmin[order[next]] <= h) active.push(order[next++]);
    active = active.filter((t) => tmax[t] > h);
    const segs = [];
    for (const t of active) {
      const i = t * 9;
      const up = [pos[i + W] > h, pos[i + 3 + W] > h, pos[i + 6 + W] > h];
      const nu = up[0] + up[1] + up[2];
      if (nu === 0 || nu === 3) continue;
      const lone = nu === 1 ? up.indexOf(true) : up.indexOf(false);
      const a = i + lone * 3;
      const b = i + ((lone + 1) % 3) * 3;
      const c = i + ((lone + 2) % 3) * 3;
      segs.push([cross(pos, a, b, U, V, W, h), cross(pos, a, c, U, V, W, h)]);
    }
    const all = chain(segs).map(describe);
    const found = holesIn(all, o);
    const still = [];
    for (const f of found) {
      const tol = Math.max(0.3, 0.15 * f.d);
      let best = null;
      let bd = tol;
      for (const col of open) {
        const dd = Math.hypot(col.u - f.c[0], col.v - f.c[1]);
        if (dd < bd && col.hi === k - 1) {
          best = col;
          bd = dd;
        }
      }
      if (best) {
        best.hi = k;
        best.su += f.c[0];
        best.sv += f.c[1];
        best.cnt += 1;
        best.u = best.su / best.cnt;
        best.v = best.sv / best.cnt;
        best.d = Math.max(best.d, f.d);
        best.rMax = Math.max(best.rMax, f.rMax);
        still.push(best);
      } else {
        const col = { u: f.c[0], v: f.c[1], su: f.c[0], sv: f.c[1], cnt: 1, d: f.d, rMax: f.rMax, lo: k, hi: k };
        col.floorBelow = !!prev && solidAt(f.c, prev);
        cols.push(col);
        still.push(col);
      }
    }
    for (const col of open) if (col.hi === k - 1) col.floorAbove = solidAt([col.u, col.v], all); // ended here
    open = still;
    prev = all;
  }
  const dz = range / levels;
  const out = [];
  for (const col of cols) {
    if (col.hi - col.lo < 1) continue; // one cut only: a dent, not a hole
    // ends at the object's bottom/top snap to it; a closed end (floor of a blind hole) gets a little extra
    let from = wmin + col.lo * dz;
    let to = wmin + (col.hi + 1) * dz;
    if (col.lo === 0) from = wmin;
    else if (col.floorBelow) from = Math.max(wmin, from - BLIND_EXTRA);
    if (col.hi === levels - 1) to = wmax;
    else if (col.floorAbove) to = Math.min(wmax, to + BLIND_EXTRA);
    out.push({ axis, u: col.u, v: col.v, d: col.d, rMax: col.rMax, from, to });
  }
  return out;
}

/** All holes of an object, as rings ready to become modifiers:
 *  [{axis, center: [x, y, z] (bed), d (hole), size: [outer, outer, length]}]. Horizontal ones only with `sideways`. */
export function findHoles(pos, { sideways = true, ...opts } = {}) {
  const out = [];
  for (const axis of sideways ? ['z', 'x', 'y'] : ['z']) {
    const [U, V, W] = AXES[axis];
    for (const h of holesAlong(pos, axis, opts)) {
      const center = [0, 0, 0];
      center[U] = h.u;
      center[V] = h.v;
      center[W] = (h.from + h.to) / 2;
      const outer = 2 * (h.rMax + ringWidth(h.d));
      const r1 = (x) => Math.round(x * 100) / 100;
      out.push({
        axis,
        center: center.map(r1),
        d: r1(h.d),
        size: [r1(outer), r1(outer), r1(h.to - h.from)],
      });
    }
  }
  // the same closed cavity can show up along several axes: keep the first (Z before X/Y)
  return out.filter(
    (h, i) => !out.slice(0, i).some((g) => g.axis !== h.axis && dist(g.center, h.center) < Math.min(g.d, h.d) / 2),
  );
}

function dist(a, b) {
  return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
}

/** Already reinforced? existing: [{center, dir, len}] of the object's cylinder modifiers (bed coordinates, dir unit
 *  vector, len along it). Same axis, close to its line and overlapping along it: survives scaling and moved ends. */
export function isKnown(hole, existing) {
  const ax = { x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] }[hole.axis];
  const tol = Math.max(0.5, hole.d / 4);
  return existing.some((e) => {
    if (Math.abs(e.dir[0] * ax[0] + e.dir[1] * ax[1] + e.dir[2] * ax[2]) < 0.99) return false;
    const d = [0, 1, 2].map((i) => hole.center[i] - e.center[i]);
    const along = d[0] * e.dir[0] + d[1] * e.dir[1] + d[2] * e.dir[2];
    const across = Math.sqrt(Math.max(0, d[0] ** 2 + d[1] ** 2 + d[2] ** 2 - along * along));
    return across < tol && Math.abs(along) < ((e.len ?? 0) + hole.size[2]) / 2;
  });
}
