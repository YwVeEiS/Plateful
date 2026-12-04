// Smart settings: look at the model (triangles in bed coordinates, mm, Z up) and suggest supports and brim.
// Runs in the browser on what the 3D view shows, so it follows rotating and moving right away.
//
// Overhangs: the model is cut into columns (cell × cell mm) and layers (cell mm high). The bottom of a piece of
// material needs support if nothing is below it within the allowed overhang (tan(angle) cells to the side) and it
// isn't a short bridge (material on both sides within BRIDGE mm). What's left and big enough counts.
// Brim: small contact area for the height (tall and thin, or small parts) tips over or comes loose.

const BED = 0.3; // mm above the bed that still counts as "on the bed"
const ANGLE = 55; // overhang from vertical that prints without support (degrees)
const BRIDGE = 20; // longest bridge without support (mm)
const MIN_REGION = 4; // mm² of unsupported bottom that matter (smaller: tips of domes, details)
const LIP = 2.5; // a ledge sticking out at most this far (mm) from what's below its lowest layer …
const LIP_HEIGHT = 3; // … and not higher than this (mm) prints without support (roof edges, chamfers)

/** Columns: z of each triangle hit per cell, sorted, paired into [bottom, top] intervals. */
function columns(pos, minX, minY, nx, ny, cell) {
  const hits = new Array(nx * ny);
  for (let t = 0; t < pos.length; t += 9) {
    const ax = pos[t], ay = pos[t + 1], az = pos[t + 2];
    const bx = pos[t + 3], by = pos[t + 4], bz = pos[t + 5];
    const cx = pos[t + 6], cy = pos[t + 7], cz = pos[t + 8];
    const d = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay); // 2 × projected area (sign = normal z)
    if (Math.abs(d) < 1e-9) continue;
    const i0 = Math.max(0, Math.ceil((Math.min(ax, bx, cx) - minX) / cell - 0.5));
    const i1 = Math.min(nx - 1, Math.floor((Math.max(ax, bx, cx) - minX) / cell - 0.5));
    const j0 = Math.max(0, Math.ceil((Math.min(ay, by, cy) - minY) / cell - 0.5));
    const j1 = Math.min(ny - 1, Math.floor((Math.max(ay, by, cy) - minY) / cell - 0.5));
    for (let j = j0; j <= j1; j++) {
      const py = minY + (j + 0.5) * cell;
      for (let i = i0; i <= i1; i++) {
        const px = minX + (i + 0.5) * cell;
        const u = ((bx - px) * (cy - py) - (cx - px) * (by - py)) / d;
        const v = ((cx - px) * (ay - py) - (ax - px) * (cy - py)) / d;
        const w = 1 - u - v;
        if (u < 0 || v < 0 || w < 0) continue;
        const k = j * nx + i;
        (hits[k] ??= []).push(u * az + v * bz + w * cz);
      }
    }
  }
  const spans = new Array(nx * ny);
  for (let k = 0; k < hits.length; k++) {
    const h = hits[k];
    if (!h || h.length < 2) continue;
    h.sort((a, b) => a - b);
    const out = [];
    for (let i = 0; i + 1 < h.length; i += 2) if (h[i + 1] - h[i] > 1e-4) out.push(h[i], h[i + 1]);
    if (out.length) spans[k] = out;
  }
  return spans;
}

function solid(spans, k, z) {
  const s = spans[k];
  if (!s) return false;
  for (let i = 0; i < s.length; i += 2) if (s[i] <= z && z <= s[i + 1]) return true;
  return false;
}

/**
 * pos: Float32Array, 9 numbers per triangle (bed coordinates, mm, Z up).
 * Returns {supports: 'off'|'auto'|'everywhere', adhesion: 'auto'|'on', overhang (mm²), footprint (mm²), height,
 * regions: [{area, x, y, z, onModel}], cell, minX, minY, nx, ny, unsupported: Set of cell keys "k:layer"}.
 */
export function analyze(pos, { angle = ANGLE, bridge = BRIDGE, minRegion = MIN_REGION, lip = LIP, maxCells = 300 } = {}) {
  let minX = Infinity, minY = Infinity, minZ = Infinity, maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
  for (let i = 0; i < pos.length; i += 3) {
    const x = pos[i], y = pos[i + 1], z = pos[i + 2];
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    if (y < minY) minY = y;
    if (y > maxY) maxY = y;
    if (z < minZ) minZ = z;
    if (z > maxZ) maxZ = z;
  }
  if (!(maxX > minX && maxY > minY && maxZ > minZ)) return null;
  const cell = Math.min(2, Math.max(0.3, Math.max(maxX - minX, maxY - minY) / maxCells));
  const nx = Math.ceil((maxX - minX) / cell) + 1;
  const ny = Math.ceil((maxY - minY) / cell) + 1;
  const spans = columns(pos, minX, minY, nx, ny, cell);
  const reach = Math.tan((angle * Math.PI) / 180); // cells to the side per layer (layer height = cell)
  const r = Math.floor(reach + 1e-6);
  const bridgeCells = Math.round(bridge / cell);

  let footprint = 0;
  const bad = []; // [k, zBottom]
  for (let k = 0; k < spans.length; k++) {
    const s = spans[k];
    if (!s) continue;
    for (let n = 0; n < s.length; n += 2) {
      const zb = s[n] - minZ;
      if (zb <= BED) {
        footprint++;
        continue;
      }
      const zq = s[n] - cell * 0.9; // one layer below (a little less: slopes exactly at the limit stay held)
      const i = k % nx, j = (k - i) / nx;
      let held = false;
      for (let dj = -r; dj <= r && !held; dj++) {
        for (let di = -r; di <= r && !held; di++) {
          if (di * di + dj * dj > reach * reach + 1e-6) continue;
          const ii = i + di, jj = j + dj;
          if (ii < 0 || jj < 0 || ii >= nx || jj >= ny) continue;
          if (zq - minZ <= BED || solid(spans, jj * nx + ii, zq)) held = true;
        }
      }
      if (held || isBridge(spans, nx, ny, i, j, zq, bridgeCells)) continue;
      bad.push(k, s[n]);
    }
  }

  // group neighbouring unsupported bottoms into regions
  const byKey = new Map();
  for (let n = 0; n < bad.length; n += 2) {
    const list = byKey.get(bad[n]) ?? [];
    list.push(bad[n + 1]);
    byKey.set(bad[n], list);
  }
  const seen = new Set();
  const regions = [];
  const unsupported = new Set();
  for (let n = 0; n < bad.length; n += 2) {
    const id = `${bad[n]}:${bad[n + 1]}`;
    if (seen.has(id)) continue;
    seen.add(id);
    const stack = [[bad[n], bad[n + 1]]];
    const members = [];
    while (stack.length) {
      const [k, z] = stack.pop();
      members.push([k, z]);
      const i = k % nx, j = (k - i) / nx;
      for (let dj = -1; dj <= 1; dj++) {
        for (let di = -1; di <= 1; di++) {
          const ii = i + di, jj = j + dj;
          if (ii < 0 || jj < 0 || ii >= nx || jj >= ny) continue;
          const kk = jj * nx + ii;
          for (const z2 of byKey.get(kk) ?? []) {
            const id2 = `${kk}:${z2}`;
            if (seen.has(id2) || Math.abs(z2 - z) > 2.5 * cell) continue;
            seen.add(id2);
            stack.push([kk, z2]);
          }
        }
      }
    }
    const area = members.length * cell * cell;
    if (area < minRegion || isLip(spans, nx, ny, members, cell, lip)) continue;
    let sx = 0, sy = 0, sz = 0, below = 0, i0 = nx, i1 = 0, j0 = ny, j1 = 0;
    for (const [k, z] of members) {
      const i = k % nx, j = (k - i) / nx;
      i0 = Math.min(i0, i); i1 = Math.max(i1, i); j0 = Math.min(j0, j); j1 = Math.max(j1, j);
      sx += minX + (i + 0.5) * cell;
      sy += minY + (j + 0.5) * cell;
      sz += z - minZ;
      // material further down in the same column: supports would have to stand on the model
      const s = spans[k];
      for (let q = 0; q < s.length; q += 2) if (s[q + 1] < z - 1e-3) { below++; break; }
      unsupported.add(`${k}:${z}`);
    }
    const m = members.length;
    regions.push({ area: Math.round(area * 10) / 10, x: sx / m, y: sy / m, z: sz / m, onModel: below > m / 2,
                   w: (i1 - i0 + 1) * cell, d: (j1 - j0 + 1) * cell });
  }
  regions.sort((a, b) => b.area - a.area);
  const overhang = regions.reduce((a, g) => a + g.area, 0);
  const foot = footprint * cell * cell;
  const height = maxZ - minZ;
  // brim: tall for its contact area, or a small contact area at all
  const tippy = foot > 0 && (height / Math.sqrt(foot) > 2.5 || foot < 60);
  return {
    supports: !regions.length ? 'off' : regions.some((g) => g.onModel) ? 'everywhere' : 'auto',
    adhesion: tippy ? 'on' : 'auto',
    overhang: Math.round(overhang),
    footprint: Math.round(foot),
    height: Math.round(height * 10) / 10,
    regions,
    cell, minX, minY, minZ, nx, ny, unsupported,
  };
}

// ledge: only a few layers high, and every part of it close to material below its lowest layer
function isLip(spans, nx, ny, members, cell, lip) {
  let lo = Infinity, hi = -Infinity;
  for (const [, z] of members) {
    lo = Math.min(lo, z);
    hi = Math.max(hi, z);
  }
  if (hi - lo > LIP_HEIGHT) return false;
  const R = Math.ceil(lip / cell);
  for (const [k, z] of members) {
    const i = k % nx, j = (k - i) / nx, zq = lo - cell * 0.9;
    let near = false;
    for (let dj = -R; dj <= R && !near; dj++) {
      for (let di = -R; di <= R && !near; di++) {
        if (di * di + dj * dj > R * R) continue;
        const ii = i + di, jj = j + dj;
        if (ii < 0 || jj < 0 || ii >= nx || jj >= ny) continue;
        if (solid(spans, jj * nx + ii, zq)) near = true;
      }
    }
    if (!near) return false;
  }
  return true;
}

// short bridge: material one layer below on both sides along x or y within `max` cells
function isBridge(spans, nx, ny, i, j, zq, max) {
  for (const [dx, dy] of [[1, 0], [0, 1]]) {
    let a = 0, b = 0;
    for (let s = 1; s <= max; s++) {
      const ii = i + dx * s, jj = j + dy * s;
      if (ii >= nx || jj >= ny) break;
      if (solid(spans, jj * nx + ii, zq)) { a = s; break; }
    }
    if (!a) continue;
    for (let s = 1; s + a <= max; s++) {
      const ii = i - dx * s, jj = j - dy * s;
      if (ii < 0 || jj < 0) break;
      if (solid(spans, jj * nx + ii, zq)) { b = s; break; }
    }
    if (b) return true;
  }
  return false;
}

/** Triangles facing down that lie on an unsupported spot (for marking them in the 3D view): indices. */
export function markTriangles(pos, res) {
  if (!res?.unsupported?.size) return [];
  const { cell, minX, minY, nx, ny } = res;
  const zs = new Map();
  for (const id of res.unsupported) {
    const [k, z] = id.split(':');
    const list = zs.get(Number(k)) ?? [];
    list.push(Number(z));
    zs.set(Number(k), list);
  }
  const out = [];
  for (let t = 0; t < pos.length; t += 9) {
    const ax = pos[t], ay = pos[t + 1], bx = pos[t + 3], by = pos[t + 4], cx = pos[t + 6], cy = pos[t + 7];
    const d = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay);
    if (d >= 0) continue; // only faces pointing down
    const mx = (ax + bx + cx) / 3, my = (ay + by + cy) / 3, mz = (pos[t + 2] + pos[t + 5] + pos[t + 8]) / 3;
    const i = Math.floor((mx - minX) / cell), j = Math.floor((my - minY) / cell);
    let hit = false;
    for (let dj = -1; dj <= 1 && !hit; dj++) {
      for (let di = -1; di <= 1 && !hit; di++) {
        const ii = i + di, jj = j + dj;
        if (ii < 0 || jj < 0 || ii >= nx || jj >= ny) continue;
        for (const z of zs.get(jj * nx + ii) ?? []) if (Math.abs(z - mz) < 2 * cell) { hit = true; break; }
      }
    }
    if (hit) out.push(t / 9);
  }
  return out;
}

// --- Best orientation -------------------------------------------------------------------------

// rotation (3×3, rows) that turns the unit vector n to point straight down (0, 0, -1)
function downRotation([x, y, z]) {
  const c = -z; // cos of the angle between n and down
  if (c > 1 - 1e-9) return [1, 0, 0, 0, 1, 0, 0, 0, 1];
  if (c < -1 + 1e-9) return [1, 0, 0, 0, -1, 0, 0, 0, -1]; // half turn about x
  // axis = n × down = (-y, x, 0), normalised
  const s = Math.hypot(x, y);
  const kx = -y / s, ky = x / s;
  const sin = s, t = 1 - c;
  return [
    t * kx * kx + c, t * kx * ky, sin * ky,
    t * kx * ky, t * ky * ky + c, -sin * kx,
    -sin * ky, sin * kx, c,
  ];
}

function rotate(pos, r) {
  const out = new Float32Array(pos.length);
  for (let i = 0; i < pos.length; i += 3) {
    const x = pos[i], y = pos[i + 1], z = pos[i + 2];
    out[i] = r[0] * x + r[1] * y + r[2] * z;
    out[i + 1] = r[3] * x + r[4] * y + r[5] * z;
    out[i + 2] = r[6] * x + r[7] * y + r[8] * z;
  }
  return out;
}

// candidate faces to lie on: the six axis directions and the biggest flat areas of the model
function candidates(pos, count = 14) {
  const byNormal = new Map();
  for (let t = 0; t < pos.length; t += 9) {
    const ux = pos[t + 3] - pos[t], uy = pos[t + 4] - pos[t + 1], uz = pos[t + 5] - pos[t + 2];
    const vx = pos[t + 6] - pos[t], vy = pos[t + 7] - pos[t + 1], vz = pos[t + 8] - pos[t + 2];
    const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    const a = Math.hypot(nx, ny, nz);
    if (a < 1e-9) continue;
    const key = `${Math.round((nx / a) * 50)},${Math.round((ny / a) * 50)},${Math.round((nz / a) * 50)}`;
    const e = byNormal.get(key);
    if (e) {
      e.area += a;
      e.n[0] += nx;
      e.n[1] += ny;
      e.n[2] += nz;
    } else byNormal.set(key, { area: a, n: [nx, ny, nz] });
  }
  const out = [[0, 0, -1], [0, 0, 1], [1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0]];
  const big = [...byNormal.values()].sort((a, b) => b.area - a.area).slice(0, count);
  for (const { n } of big) {
    const l = Math.hypot(...n);
    const u = n.map((v) => v / l);
    if (!out.some((o) => o[0] * u[0] + o[1] * u[1] + o[2] * u[2] > 0.999)) out.push(u);
  }
  return out;
}

/**
 * Lie the model on the face with the fewest overhangs. Keeps the file's orientation unless another one
 * is clearly better (many files are already made for printing). pos: triangles as they are placed now.
 * Returns null (keep it) or {rotation: 3×3 rows, overhang, before}.
 */
export function bestOrientation(pos, { maxCells = 120 } = {}) {
  const now = analyze(pos, { maxCells });
  if (!now || now.overhang === 0) return null;
  let best = null;
  for (const n of candidates(pos)) {
    const r = downRotation(n);
    const res = analyze(rotate(pos, r), { maxCells });
    if (!res) continue;
    const score = res.overhang - Math.min(res.footprint, 2000) / 100; // equal overhangs: the steadier one
    if (!best || score < best.score) best = { score, rotation: r, overhang: res.overhang };
  }
  if (!best || best.overhang > now.overhang - Math.max(20, now.overhang * 0.3)) return null;
  return { rotation: best.rotation, overhang: best.overhang, before: now.overhang };
}
