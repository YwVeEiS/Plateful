// Painting on the model (M5): colours, enforce/block supports, enforce/block seam.
// Painting goes onto the triangles of the mesh from the file, the way Orca stores it as paint_color / paint_supports / paint_seam.
// State: colour 0 = the object's filament (unpainted), n = filament n; supports and seam 0 = nothing, 1 = enforce, 2 = block.
// At the brush edge the brush splits triangles into quarters like Orca (lib/paintTree.js) until they are small enough; a triangle then has
// a subdivision tree per layer instead of a single state.
// One entry per mesh of the file (key: STL/OBJ "mesh", 3MF "path#object-id"). All copies and all objects that use the same
// mesh share the painting. Existing painting from a 3MF is taken over (geometry.userData.paint);
// only what was changed here goes to the backend (255 = leave the triangle unchanged, 254 = tree).
//
// Display: the geometry gets its own buffers. Slots 0…n-1 are the file's triangles, after them the leaves of split
// triangles (the split triangle itself is collapsed to a point for that). Hits on slot f belong to triangle
// slotRoot[f]. Brush and fill always use the original vertices (view.base).

import {
  TREE,
  decodeTree,
  splitVerts,
  collapse,
  forLeaves,
  leafCount,
  dominant,
  mapStates,
  maxState,
  isLeaf,
} from './paintTree.js';

export const LAYERS = ['color', 'supports', 'seam'];
export const MAX_COLORS = 16;
export const KEEP = 255;
export { TREE };
const TOP = { color: MAX_COLORS, supports: 2, seam: 2 };
const MARKS = {
  supports: ['#30d158', '#ff453a'], // enforce, block
  seam: ['#0a84ff', '#ff9f0a'],
};
const FILL_ANGLE = 30; // degrees: fill crosses edges that are flatter
const UNDO_MAX = 30;
const MIN_EDGE = 0.05; // mm: smallest edge when splitting
const MAX_DEPTH = 10; // split at most this often (4^10 leaves per triangle)

export function createPainter(
  THREE,
  { sources, objects, camera, dom, controls, root, palette = [], accent, onchange },
) {
  const entries = new Map(); // key → {key, n, views, layers, dirty, trees}
  const byGeo = new Map(); // Geometrie → {entry, view}

  const meshes = [];
  for (const s of sources) s.object.traverse((o) => o.isMesh && o.geometry?.attributes?.position && meshes.push(o));
  // indexed meshes (e.g. from the Three.js 3MF loader) don't match the file's triangle order: then don't paint at all,
  // otherwise meshes sharing a material without colour values would turn black
  if (!meshes.some((o) => o.geometry.index)) {
    for (const o of meshes) {
      const geo = o.geometry;
      if (byGeo.has(geo)) continue;
      const n = geo.attributes.position.count / 3;
      const fileKey = geo.userData?.key;
      const key = fileKey ?? 'mesh';
      let e = entries.get(key);
      if (!e) entries.set(key, (e = { key, n: 0, views: [] }));
      let offset = 0;
      if (fileKey) {
        if (e.n && e.n !== n) continue;
        e.n = n;
      } else {
        // STL/OBJ: several meshes one after another as in the file
        offset = e.n;
        e.n += n;
      }
      geo.computeBoundingSphere();
      geo.computeBoundingBox();
      const base = geo.attributes.position.array.slice(0, n * 9);
      const baseNor = geo.attributes.normal ? geo.attributes.normal.array.slice(0, n * 9) : faceNormals(base);
      const view = {
        entry: e,
        mesh: o,
        geo,
        offset,
        n,
        base,
        baseNor,
        extruder: o.userData?.extruder ?? 1,
        cache: null,
        pos: null,
      };
      e.views.push(view);
      byGeo.set(geo, { entry: e, view });
    }
    for (const e of entries.values()) {
      e.layers = Object.fromEntries(LAYERS.map((l) => [l, new Uint8Array(e.n)]));
      e.dirty = Object.fromEntries(LAYERS.map((l) => [l, new Uint8Array(e.n)]));
      e.trees = Object.fromEntries(LAYERS.map((l) => [l, new Map()]));
      for (const v of e.views) {
        const p = v.geo.userData?.paint;
        if (!p) continue;
        for (const l of LAYERS) {
          e.layers[l].set(p[l].subarray(0, v.n), v.offset);
          for (const [t, code] of p.codes?.[l] ?? []) {
            try {
              const node = mapStates(decodeTree(code), (s) => Math.min(s, TOP[l]));
              if (!isLeaf(node)) e.trees[l].set(v.offset + t, node);
            } catch {
              // broken code: the most common state from the reader stays
            }
          }
        }
        if (e.key !== 'mesh') break; // 3MF: all meshes of a key are the same
      }
    }
  }

  let enabled = false;
  let layer = 'color';
  let tool = 'brush'; // brush | fill | erase
  let state = 1; // colour: filament number (1 = base colour); supports/seam: 1 enforce, 2 block
  let radius = 3; // mm
  let colors = palette.map((c) => new THREE.Color(c || '#c9ccd1'));
  const undo = [];
  let version = 0;

  // --- Anzeige ------------------------------------------------------------------------------------
  const tmp = new THREE.Color();
  const grey = new THREE.Color('#5c6068');
  const marks = Object.fromEntries(Object.entries(MARKS).map(([k, v]) => [k, v.map((c) => new THREE.Color(c))]));

  function faceNormals(pos) {
    const out = new Float32Array(pos.length);
    for (let t = 0; t < pos.length / 9; t++) writeNormal(out, pos, t);
    return out;
  }

  function writeNormal(out, pos, t) {
    const o = t * 9;
    const ux = pos[o + 3] - pos[o];
    const uy = pos[o + 4] - pos[o + 1];
    const uz = pos[o + 5] - pos[o + 2];
    const vx = pos[o + 6] - pos[o];
    const vy = pos[o + 7] - pos[o + 1];
    const vz = pos[o + 8] - pos[o + 2];
    let nx = uy * vz - uz * vy;
    let ny = uz * vx - ux * vz;
    let nz = ux * vy - uy * vx;
    const l = Math.hypot(nx, ny, nz) || 1;
    nx /= l;
    ny /= l;
    nz /= l;
    for (let k = 0; k < 3; k++) {
      out[o + k * 3] = nx;
      out[o + k * 3 + 1] = ny;
      out[o + k * 3 + 2] = nz;
    }
  }

  // displayed layer: when painting supports/seam their markers, otherwise the colours
  const shown = () => (enabled && layer !== 'color' ? layer : 'color');

  function baseColor(s) {
    return colors[s > 0 ? s - 1 : 0] ?? colors[0] ?? grey;
  }

  // colour of a leaf: colour state c, when painting supports/seam plus their state m
  function shadeLeaf(view, c, m, out) {
    out.copy(baseColor(c || view.extruder));
    if (shown() === 'color') return out;
    if (m) out.copy(marks[layer][m - 1]);
    else out.lerp(grey, 0.55);
    return out;
  }

  // colour of a leaf with state s of the displayed layer on triangle gi
  function shade(entry, view, gi, s, out) {
    return shown() === 'color' ? shadeLeaf(view, s, 0, out) : shadeLeaf(view, entry.layers.color[gi], s, out);
  }

  // tree used to draw triangle gi: the displayed layer's, otherwise (for supports/seam) the colour tree
  function drawTree(entry, gi) {
    const L = shown();
    const node = entry.trees[L].get(gi);
    if (node !== undefined || L === 'color') return { node, own: true };
    return { node: entry.trees.color.get(gi), own: false };
  }

  function writeColor(view, slot, c) {
    const a = view.col;
    for (let k = 0; k < 3; k++) {
      const o = slot * 9 + k * 3;
      a[o] = c.r;
      a[o + 1] = c.g;
      a[o + 2] = c.b;
    }
  }

  function collapseSlot(view, slot) {
    const p = view.pos;
    const o = slot * 9;
    for (let k = 3; k < 9; k++) p[o + k] = p[o + (k % 3)];
  }

  // redraw triangle t (in the view's mesh): unsplit in its slot, split as leaves at the back
  function drawRoot(view, t) {
    const entry = view.entry;
    const L = shown();
    const gi = view.offset + t;
    const { node, own } = drawTree(entry, gi);
    const old = view.slots.get(t);
    if (node === undefined) {
      if (old) {
        for (let i = old[0]; i < old[0] + old[1]; i++) collapseSlot(view, i);
        view.garbage += old[1];
        view.slots.delete(t);
        view.pos.set(view.base.subarray(t * 9, t * 9 + 9), t * 9);
      }
      writeColor(view, t, shade(entry, view, gi, entry.layers[L][gi], tmp));
      return;
    }
    const cnt = leafCount(node);
    let start;
    if (old && old[1] === cnt) start = old[0];
    else {
      if (old) {
        for (let i = old[0]; i < old[0] + old[1]; i++) collapseSlot(view, i);
        view.garbage += old[1];
      }
      if (view.used + cnt > view.cap) {
        view.stale = true; // no room left: rebuild at the next finish
        return;
      }
      start = view.used;
      view.used += cnt;
      view.slotRoot.fill(t, start, start + cnt);
      view.slots.set(t, [start, cnt]);
    }
    collapseSlot(view, t);
    const b = view.base;
    const o = t * 9;
    let i = start;
    forLeaves(
      node,
      [b[o], b[o + 1], b[o + 2]],
      [b[o + 3], b[o + 4], b[o + 5]],
      [b[o + 6], b[o + 7], b[o + 8]],
      (s, p, q, r) => {
        const so = i * 9;
        view.pos.set(p, so);
        view.pos.set(q, so + 3);
        view.pos.set(r, so + 6);
        writeNormal(view.nor, view.pos, i);
        writeColor(view, i, own ? shade(entry, view, gi, s, tmp) : shadeLeaf(view, s, entry.layers[L][gi], tmp));
        i += 1;
      },
    );
  }

  // create own buffers for a view (with room for more leaves) and draw everything
  function rebuild(view) {
    const entry = view.entry;
    const own = [];
    let extra = 0;
    const roots = new Set(entry.trees[shown()].keys());
    for (const gi of entry.trees.color.keys()) roots.add(gi);
    for (const gi of roots) {
      const t = gi - view.offset;
      if (t < 0 || t >= view.n) continue;
      const { node } = drawTree(entry, gi);
      if (node === undefined) continue;
      own.push(t);
      extra += leafCount(node);
    }
    const cap = view.n + extra + Math.max(2048, extra >> 1);
    view.cap = cap;
    view.pos = new Float32Array(cap * 9);
    view.nor = new Float32Array(cap * 9);
    view.col = new Float32Array(cap * 9);
    view.pos.set(view.base);
    view.nor.set(view.baseNor);
    view.slotRoot = new Int32Array(cap);
    for (let t = 0; t < view.n; t++) view.slotRoot[t] = t;
    view.slots = new Map();
    view.used = view.n;
    view.garbage = 0;
    view.stale = false;
    for (let t = 0; t < view.n; t++)
      writeColor(view, t, shade(entry, view, view.offset + t, entry.layers[shown()][view.offset + t], tmp));
    for (const t of own) drawRoot(view, t);
    const g = view.geo;
    g.setAttribute('position', new THREE.BufferAttribute(view.pos, 3));
    g.setAttribute('normal', new THREE.BufferAttribute(view.nor, 3));
    g.setAttribute('color', new THREE.BufferAttribute(view.col, 3));
    g.setDrawRange(0, view.used * 3);
    const mats = Array.isArray(view.mesh.material) ? view.mesh.material : [view.mesh.material];
    for (const m of mats) {
      if (!m || m.vertexColors) continue;
      m.vertexColors = true;
      m.color?.set('#ffffff');
      m.needsUpdate = true;
    }
  }

  function prepare(view) {
    if (!view.pos) rebuild(view);
  }

  // upload changed views (or rebuild them if the room wasn't enough)
  function upload(view) {
    if (view.stale) {
      rebuild(view);
      return;
    }
    const g = view.geo;
    g.attributes.position.needsUpdate = true;
    g.attributes.normal.needsUpdate = true;
    g.attributes.color.needsUpdate = true;
    g.setDrawRange(0, view.used * 3);
  }

  function refresh(entry) {
    for (const view of entry.views) rebuild(view);
  }

  function refreshAll() {
    for (const e of entries.values()) refresh(e);
  }

  function painted() {
    for (const e of entries.values())
      for (const l of LAYERS) if (e.trees[l].size || e.layers[l].some((v) => v)) return true;
    return false;
  }

  // only colour when there is something to show (otherwise the normal material stays)
  function show() {
    if (enabled || painted()) refreshAll();
  }

  // new content for triangle gi of the current layer (number or tree)
  function apply(entry, gi, node, touched) {
    const L = layer;
    if (isLeaf(node)) {
      entry.trees[L].delete(gi);
      entry.layers[L][gi] = node;
    } else {
      entry.trees[L].set(gi, node);
      entry.layers[L][gi] = dominant(node);
    }
    entry.dirty[L][gi] = 1; // even with the same value: replaces fine painting from the file
    touched.dirty = true;
    for (const view of entry.views) {
      const t = gi - view.offset;
      if (t < 0 || t >= view.n) continue;
      prepare(view);
      drawRoot(view, t);
      touched.add(view);
    }
  }

  function current(entry, gi) {
    return entry.trees[layer].get(gi) ?? entry.layers[layer][gi];
  }

  function flush(touched) {
    for (const view of touched) upload(view);
    return touched.size > 0 || !!touched.dirty;
  }

  // --- Geometry per part (only when needed, from the original vertices) ------------------------------------
  function geom(view) {
    if (view.cache) return view.cache;
    const pos = view.base;
    const n = view.n;
    const cen = new Float32Array(n * 3);
    const rad = new Float32Array(n);
    const nor = new Float32Array(n * 3);
    const a = new THREE.Vector3();
    const b = new THREE.Vector3();
    const c = new THREE.Vector3();
    const ab = new THREE.Vector3();
    const ac = new THREE.Vector3();
    for (let t = 0; t < n; t++) {
      a.fromArray(pos, t * 9);
      b.fromArray(pos, t * 9 + 3);
      c.fromArray(pos, t * 9 + 6);
      const cx = (a.x + b.x + c.x) / 3;
      const cy = (a.y + b.y + c.y) / 3;
      const cz = (a.z + b.z + c.z) / 3;
      cen[t * 3] = cx;
      cen[t * 3 + 1] = cy;
      cen[t * 3 + 2] = cz;
      rad[t] = Math.sqrt(
        Math.max(
          (a.x - cx) ** 2 + (a.y - cy) ** 2 + (a.z - cz) ** 2,
          (b.x - cx) ** 2 + (b.y - cy) ** 2 + (b.z - cz) ** 2,
          (c.x - cx) ** 2 + (c.y - cy) ** 2 + (c.z - cz) ** 2,
        ),
      );
      ab.subVectors(b, a);
      ac.subVectors(c, a);
      ab.cross(ac).normalize();
      nor[t * 3] = ab.x;
      nor[t * 3 + 1] = ab.y;
      nor[t * 3 + 2] = ab.z;
    }
    view.cache = { cen, rad, nor, adj: null };
    return view.cache;
  }

  // neighbours across shared edges (vertices merged by position)
  function adjacency(view) {
    const g = geom(view);
    if (g.adj) return g.adj;
    const pos = view.base;
    const ids = new Map();
    const vid = new Uint32Array(view.n * 3);
    const q = (v) => Math.round(v * 1e4);
    for (let i = 0; i < view.n * 3; i++) {
      const key = `${q(pos[i * 3])},${q(pos[i * 3 + 1])},${q(pos[i * 3 + 2])}`;
      let id = ids.get(key);
      if (id === undefined) {
        id = ids.size;
        ids.set(key, id);
      }
      vid[i] = id;
    }
    const edges = new Map();
    const adj = Array.from({ length: view.n }, () => []);
    for (let t = 0; t < view.n; t++) {
      for (let k = 0; k < 3; k++) {
        const u = vid[t * 3 + k];
        const v = vid[t * 3 + ((k + 1) % 3)];
        const key = u < v ? u * 4294967296 + v : v * 4294967296 + u;
        const other = edges.get(key);
        if (other === undefined) edges.set(key, t);
        else {
          adj[t].push(other);
          adj[other].push(t);
        }
      }
    }
    g.adj = adj;
    return adj;
  }

  // --- Zeiger ---------------------------------------------------------------------------------------
  const ray = new THREE.Raycaster();
  const ndc = new THREE.Vector2();
  function hit(e) {
    const r = dom.getBoundingClientRect();
    ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ndc, camera);
    for (const h of ray.intersectObjects(objects(), true)) {
      const info = h.object.isMesh && byGeo.get(h.object.geometry);
      if (!info || h.faceIndex == null) continue;
      const v = info.view;
      const t = v.pos ? v.slotRoot[h.faceIndex] : h.faceIndex;
      if (t >= 0 && t < v.n) return { ...info, h, t };
    }
    return null;
  }

  const cursor = new THREE.Mesh(
    new THREE.SphereGeometry(1, 24, 16),
    new THREE.MeshBasicMaterial({
      color: new THREE.Color(accent || '#34c759'),
      transparent: true,
      opacity: 0.28,
      depthWrite: false,
    }),
  );
  cursor.visible = false;
  cursor.renderOrder = 10;
  root.add(cursor);
  const inv = new THREE.Matrix4();

  function moveCursor(found) {
    if (!found || !enabled || tool === 'fill') {
      cursor.visible = false;
      return;
    }
    cursor.position.copy(found.h.point.clone().applyMatrix4(inv.copy(root.matrixWorld).invert()));
    cursor.scale.setScalar(radius);
    cursor.visible = true;
  }

  function value() {
    return tool === 'erase' ? 0 : state;
  }

  // --- Pinsel ---------------------------------------------------------------------------------------
  const P = new THREE.Vector3();
  const tri = new THREE.Triangle();
  const closest = new THREE.Vector3();
  const brushState = { r2: 0, lim2: 0, v: 0 };

  const d2 = (p) => (p[0] - P.x) ** 2 + (p[1] - P.y) ** 2 + (p[2] - P.z) ** 2;

  // paint a node with vertices a, b, c under the brush sphere; returns the same node if nothing changes
  function paintNode(node, a, b, c, depth) {
    const { r2, lim2, v } = brushState;
    if (d2(a) <= r2 && d2(b) <= r2 && d2(c) <= r2) return v; // completely inside
    tri.a.fromArray(a);
    tri.b.fromArray(b);
    tri.c.fromArray(c);
    tri.closestPointToPoint(P, closest);
    if (closest.distanceToSquared(P) > r2) return node; // completely outside
    if (node === v) return node;
    const e2 = Math.max(
      (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2,
      (b[0] - c[0]) ** 2 + (b[1] - c[1]) ** 2 + (b[2] - c[2]) ** 2,
      (c[0] - a[0]) ** 2 + (c[1] - a[1]) ** 2 + (c[2] - a[2]) ** 2,
    );
    if (isLeaf(node) && (e2 <= lim2 || depth >= MAX_DEPTH)) {
      // small enough: decide by the centroid
      const m = [(a[0] + b[0] + c[0]) / 3, (a[1] + b[1] + c[1]) / 3, (a[2] + b[2] + c[2]) / 3];
      return d2(m) <= r2 ? v : node;
    }
    const code = isLeaf(node) ? 3 : node.c;
    const kv = splitVerts(code, a, b, c);
    let changed = isLeaf(node);
    const k = kv.map((p, i) => {
      const old = isLeaf(node) ? node : node.k[i];
      const nk = paintNode(old, p[0], p[1], p[2], depth + 1);
      if (nk !== old) changed = true;
      return nk;
    });
    if (!changed) return node;
    return collapse({ c: code, k });
  }

  function brush(found) {
    const { entry, view, h } = found;
    const g = geom(view);
    const pos = view.base;
    P.copy(h.point);
    h.object.worldToLocal(P);
    const scale = h.object.matrixWorld.getMaxScaleOnAxis() || 1;
    const r = radius / scale;
    const lim = Math.max(MIN_EDGE, radius / 4) / scale;
    brushState.r2 = r * r;
    brushState.lim2 = lim * lim;
    brushState.v = value();
    const touched = new Set();
    for (let t = 0; t < view.n; t++) {
      const dx = g.cen[t * 3] - P.x;
      const dy = g.cen[t * 3 + 1] - P.y;
      const dz = g.cen[t * 3 + 2] - P.z;
      const reach = r + g.rad[t];
      if (dx * dx + dy * dy + dz * dz > reach * reach) continue;
      const o = t * 9;
      const gi = view.offset + t;
      const old = current(entry, gi);
      const node = paintNode(
        old,
        [pos[o], pos[o + 1], pos[o + 2]],
        [pos[o + 3], pos[o + 4], pos[o + 5]],
        [pos[o + 6], pos[o + 7], pos[o + 8]],
        0,
      );
      if (node !== old) apply(entry, gi, node, touched);
    }
    return flush(touched);
  }

  function fill(found) {
    const { entry, view, t: start } = found;
    const g = geom(view);
    const adj = adjacency(view);
    const v = value();
    const lim = Math.cos((FILL_ANGLE * Math.PI) / 180);
    const seen = new Uint8Array(view.n);
    const stack = [start];
    seen[start] = 1;
    const touched = new Set();
    while (stack.length) {
      const t = stack.pop();
      const gi = view.offset + t;
      if (current(entry, gi) !== v || !entry.dirty[layer][gi]) apply(entry, gi, v, touched);
      for (const u of adj[t]) {
        if (seen[u]) continue;
        const dot =
          g.nor[t * 3] * g.nor[u * 3] + g.nor[t * 3 + 1] * g.nor[u * 3 + 1] + g.nor[t * 3 + 2] * g.nor[u * 3 + 2];
        if (dot < lim) continue;
        seen[u] = 1;
        stack.push(u);
      }
    }
    return flush(touched);
  }

  function snapshot() {
    const snap = [];
    for (const e of entries.values()) {
      snap.push({ e, l: layer, a: e.layers[layer].slice(), d: e.dirty[layer].slice(), tr: new Map(e.trees[layer]) });
    }
    undo.push(snap);
    if (undo.length > UNDO_MAX) undo.shift();
  }

  function emit() {
    version += 1;
    onchange?.({ paint: data(), version, colors: usedColors(), canUndo: undo.length > 0 });
  }

  let stroke = null;
  const pointers = new Set();
  function onDown(e) {
    pointers.add(e.pointerId);
    if (!enabled) return;
    if ((e.pointerType === 'mouse' && e.button !== 0) || pointers.size > 1) {
      cancelStroke();
      return;
    }
    const found = hit(e);
    if (!found) return; // missed: rotate the view
    controls.enabled = false;
    try {
      dom.setPointerCapture?.(e.pointerId);
    } catch {
      // pointer already gone
    }
    for (const v of found.entry.views) prepare(v);
    snapshot();
    stroke = { id: e.pointerId, changed: false };
    if (tool === 'fill') {
      stroke.changed = fill(found);
      finishStroke();
    } else {
      stroke.changed = brush(found);
      moveCursor(found);
    }
  }
  function onMove(e) {
    if (!enabled) return;
    const found = hit(e);
    moveCursor(found);
    if (!stroke || stroke.id !== e.pointerId || !found) return;
    if (brush(found)) stroke.changed = true;
  }
  function finishStroke() {
    if (!stroke) return;
    const changed = stroke.changed;
    stroke = null;
    controls.enabled = true;
    // many discarded leaves: clean up the buffers
    for (const e of entries.values())
      for (const v of e.views) if (v.pos && v.garbage > Math.max(4096, v.used / 2)) rebuild(v);
    if (changed) emit();
    else undo.pop();
  }
  function cancelStroke() {
    if (stroke) finishStroke();
  }
  function onUp(e) {
    pointers.delete(e.pointerId);
    if (stroke && stroke.id === e.pointerId) finishStroke();
  }
  function onLeave() {
    cursor.visible = false;
  }
  show();
  dom.addEventListener('pointerdown', onDown);
  dom.addEventListener('pointermove', onMove);
  dom.addEventListener('pointerup', onUp);
  dom.addEventListener('pointercancel', onUp);
  dom.addEventListener('pointerleave', onLeave);

  // --- Daten ----------------------------------------------------------------------------------------
  // [{key, n, color?, supports?, seam?, trees?: {layer: Map(triangle → node)}}]: per layer one value per triangle,
  // KEEP (255) = leave as in the file, TREE (254) = tree from trees
  function data() {
    const out = [];
    for (const e of entries.values()) {
      const item = { key: e.key, n: e.n };
      let any = false;
      for (const l of LAYERS) {
        const d = e.dirty[l];
        if (!d.some((v) => v)) continue;
        const a = new Uint8Array(e.n).fill(KEEP);
        let trees = null;
        for (let i = 0; i < e.n; i++) {
          if (!d[i]) continue;
          const node = e.trees[l].get(i);
          if (node === undefined) a[i] = e.layers[l][i];
          else {
            a[i] = TREE;
            (trees ??= new Map()).set(i, node);
          }
        }
        item[l] = a;
        if (trees) (item.trees ??= {})[l] = trees;
        any = true;
      }
      if (any) out.push(item);
    }
    return out;
  }

  // highest used colour (filament number), at least 1
  function usedColors() {
    let m = 1;
    for (const e of entries.values()) {
      for (const v of e.layers.color) if (v > m) m = v;
      for (const node of e.trees.color.values()) m = Math.max(m, maxState(node));
    }
    return m;
  }

  return {
    get available() {
      return entries.size > 0;
    },
    setEnabled(on) {
      enabled = on;
      if (!on) {
        cancelStroke();
        cursor.visible = false;
      }
      show();
    },
    setLayer(l) {
      if (LAYERS.includes(l)) layer = l;
      show();
    },
    setTool(t) {
      tool = t;
      if (t === 'fill') cursor.visible = false;
    },
    setState(s) {
      state = s;
    },
    setRadius(mm) {
      radius = Math.max(0.2, Math.min(50, mm));
      cursor.scale.setScalar(radius);
    },
    setPalette(list) {
      colors = list.map((c) => new THREE.Color(c || '#c9ccd1'));
      show();
    },
    undo() {
      const snap = undo.pop();
      if (!snap) return;
      for (const s of snap) {
        s.e.layers[s.l].set(s.a);
        s.e.dirty[s.l].set(s.d);
        s.e.trees[s.l] = s.tr;
      }
      refreshAll();
      emit();
    },
    // clear a whole layer (e.g. all support markers)
    clear(l = layer) {
      snapshot();
      for (const e of entries.values()) {
        e.layers[l].fill(0);
        e.dirty[l].fill(1);
        e.trees[l] = new Map();
      }
      refreshAll();
      emit();
    },
    // rename filament numbers, e.g. after removing a colour: map[old] = new
    remapColors(map) {
      for (const e of entries.values()) {
        const a = e.layers.color;
        for (let i = 0; i < a.length; i++) {
          const v = map[a[i]] ?? a[i];
          if (v !== a[i]) {
            a[i] = v;
            e.dirty.color[i] = 1;
          }
        }
        for (const [i, node] of e.trees.color) {
          let hit = false;
          const nn = mapStates(node, (s) => {
            const v = map[s] ?? s;
            if (v !== s) hit = true;
            return v;
          });
          if (!hit) continue;
          if (isLeaf(nn)) {
            e.trees.color.delete(i);
            a[i] = nn;
          } else e.trees.color.set(i, nn);
          e.dirty.color[i] = 1;
        }
      }
      refreshAll();
      emit();
    },
    restore(list) {
      for (const item of list ?? []) {
        const e = entries.get(item.key);
        if (!e || item.n !== e.n) continue;
        for (const l of LAYERS) {
          const a = item[l];
          if (a?.length !== e.n) continue;
          for (let i = 0; i < e.n; i++) {
            if (a[i] === KEEP) continue;
            const node = a[i] === TREE ? item.trees?.[l]?.get(i) : a[i];
            if (node === undefined) continue;
            if (isLeaf(node)) {
              e.trees[l].delete(i);
              e.layers[l][i] = node;
            } else {
              e.trees[l].set(i, node);
              e.layers[l][i] = dominant(node);
            }
            e.dirty[l][i] = 1;
          }
        }
      }
      show();
    },
    data,
    usedColors,
    dispose() {
      dom.removeEventListener('pointerdown', onDown);
      dom.removeEventListener('pointermove', onMove);
      dom.removeEventListener('pointerup', onUp);
      dom.removeEventListener('pointercancel', onUp);
      dom.removeEventListener('pointerleave', onLeave);
      root.remove(cursor);
      cursor.geometry.dispose();
      cursor.material.dispose();
    },
  };
}

// for the slice job: states per triangle gzip-compressed as Base64 (almost everything is 0)
export async function packLayer(arr) {
  const stream = new Blob([arr]).stream().pipeThrough(new CompressionStream('gzip'));
  const buf = new Uint8Array(await new Response(stream).arrayBuffer());
  let s = '';
  for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode(...buf.subarray(i, i + 0x8000));
  return btoa(s);
}

// trees of a layer for the slice job: lines "triangle Orca-code", gzip+Base64
export async function packTrees(map) {
  const { encodeTree } = await import('./paintTree.js');
  let text = '';
  for (const [i, node] of map) text += `${i} ${encodeTree(node)}\n`;
  return packLayer(new TextEncoder().encode(text));
}
