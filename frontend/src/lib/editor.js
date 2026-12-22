// Editing in 3D: select, move, rotate, scale objects on the plate, lay them on a face,
// arrange, duplicate. Everything in bed coordinates (mm, Z up, 0/0 = front left corner) inside `root`.
// Result for the backend: [{src, m: [12 numbers, 3MF transform]}] (see backend/app/engine/scene.py).

const GAP = 6; // mm gap when arranging
const MARGIN = 4;
const MAX_PER_PLATE = 100; // like MAX_ITEMS in the backend
const MAX_PLATES = 51; // plate 1 + 50 more

export function toM12(m) {
  const e = m.elements;
  return [e[0], e[1], e[2], e[4], e[5], e[6], e[8], e[9], e[10], e[12], e[13], e[14]].map(
    (v) => Math.round(v * 1e6) / 1e6,
  );
}

export function fromM12(THREE, a) {
  return new THREE.Matrix4().set(a[0], a[3], a[6], a[9], a[1], a[4], a[7], a[10], a[2], a[5], a[8], a[11], 0, 0, 0, 1);
}

/** Factor (≤ 1) that makes an object of size {w, d, h} fit on a square bed with `margin` mm free at the
 *  sides; 1 when it already fits. `height` = build height (default: bed). Rounded down to 0.1 % so it
 *  never lands just outside. */
export function fitFactor({ w, d, h }, bed, margin = MARGIN, height = bed) {
  const room = bed - 2 * margin;
  if (!(room > 0) || !(w > 0) || !(d > 0) || !(h > 0)) return null;
  const f = Math.min(room / w, room / d, height / h);
  return f >= 1 ? 1 : Math.floor(f * 1000) / 1000;
}

import {
  payload,
  partGeometry,
  partMaterial,
  partMatrix,
  partsKey,
  maxExtruder,
  MAX_PARTS,
  MAX_RANGES,
} from './parts.js';
import { isKnown, RING_SETTINGS } from './holes.js';

export function createEditor(
  THREE,
  { root, bed, camera, dom, controls, sources, initial, accent, onchange, onredraw },
) {
  // sources: [{src, object}] templates without own placement; initial: [{src, m: Matrix4}]
  const tmpl = new Map(sources.map((s) => [s.src, s.object]));
  const names = new Map(sources.map((s) => [s.src, s.name || '']));
  const ray = new THREE.Raycaster();
  const ndc = new THREE.Vector2();
  let items = [];
  let selected = -1;
  let enabled = false;
  let mode = 'move'; // move | flat
  let extra; // only set when the further plates (many copies) have changed
  let extraNow = []; // further plates as they are now (for undo)
  // undo/redo of the placement: snapshots before each change
  const past = [];
  const future = [];
  const MAX_UNDO = 50;
  const startKey = JSON.stringify(initial.map((i) => [i.src, toM12(i.m)]));

  const helper = new THREE.Box3Helper(new THREE.Box3(), new THREE.Color(accent || '#34c759'));
  helper.visible = false;
  root.add(helper);

  // cutting plane (cut): semi-transparent face above the chosen object
  const cutPlane = new THREE.Mesh(
    new THREE.PlaneGeometry(1, 1),
    new THREE.MeshBasicMaterial({
      color: new THREE.Color(accent || '#34c759'),
      transparent: true,
      opacity: 0.35,
      side: THREE.DoubleSide,
      depthWrite: false,
    }),
  );
  cutPlane.visible = false;
  cutPlane.renderOrder = 2;
  root.add(cutPlane);

  // parts per source (lib/parts.js); preview as a group of its own per object that follows its placement
  const partsMap = new Map(); // src → {parts: [...], ranges: [...], adaptive: {quality} | null}
  const ghostGeo = new Map(); // src → [BufferGeometry per part]
  const ghostMat = {};
  const ghostVer = new Map();

  function spec(src) {
    if (!partsMap.has(src)) partsMap.set(src, { parts: [], ranges: [], adaptive: null });
    return partsMap.get(src);
  }

  function fillGhost(it) {
    for (const c of [...it.ghost.children]) it.ghost.remove(c);
    const geos = ghostGeo.get(it.src) || [];
    const list = partsMap.get(it.src)?.parts || [];
    geos.forEach((g, k) => {
      const kind = list[k]?.kind || 'modifier';
      ghostMat[kind] ??= partMaterial(THREE, kind);
      const mesh = new THREE.Mesh(g, ghostMat[kind]);
      mesh.renderOrder = 3;
      it.ghost.add(mesh);
    });
  }

  async function rebuildGhosts(src) {
    const v = (ghostVer.get(src) || 0) + 1;
    ghostVer.set(src, v);
    const list = partsMap.get(src)?.parts || [];
    const geos = [];
    for (const p of list) geos.push(await partGeometry(THREE, p));
    if (ghostVer.get(src) !== v) {
      for (const g of geos) g.dispose();
      return;
    }
    for (const g of ghostGeo.get(src) || []) g.dispose();
    ghostGeo.set(src, geos);
    for (const it of items) if (it.src === src) fillGhost(it);
    onredraw?.(); // the part shapes arrive later than the command (render on demand in ModelView)
  }

  function add(src, m) {
    const obj = tmpl.get(src).clone();
    obj.matrixAutoUpdate = false;
    obj.matrix.copy(m);
    obj.userData.src = src;
    root.add(obj);
    obj.updateMatrixWorld(true);
    const ghost = new THREE.Group();
    ghost.matrixAutoUpdate = false;
    ghost.matrix.copy(m);
    ghost.visible = enabled;
    root.add(ghost);
    const it = { src, obj, ghost };
    fillGhost(it);
    items.push(it);
    return items.length - 1;
  }

  function drop(it) {
    root.remove(it.obj);
    root.remove(it.ghost);
  }

  function clear() {
    for (const it of items) drop(it);
    items = [];
  }

  function load(list) {
    clear();
    for (const i of list) add(i.src, i.m.clone());
  }
  load(initial);

  function snap() {
    return { list: items.map((it) => ({ src: it.src, m: it.obj.matrix.clone() })), extra: extraNow, selected };
  }
  // call before every change of the placement
  function remember() {
    past.push(snap());
    if (past.length > MAX_UNDO) past.shift();
    future.length = 0;
  }
  function apply(s) {
    load(s.list);
    selected = s.selected < items.length ? s.selected : -1;
    extra = s.extra;
    extraNow = s.extra;
    emit();
  }

  // box in the bed coordinate system (root is only rotated/moved, axes stay axis-aligned)
  const inv = new THREE.Matrix4();
  function box(it) {
    it.obj.updateMatrixWorld(true);
    const b = new THREE.Box3().setFromObject(it.obj, true);
    inv.copy(root.matrixWorld).invert();
    return b.applyMatrix4(inv);
  }

  function setMatrix(it, m) {
    it.obj.matrix.copy(m);
    it.obj.matrixWorldNeedsUpdate = true;
    it.obj.updateMatrixWorld(true);
    it.ghost.matrix.copy(m);
    it.ghost.matrixWorldNeedsUpdate = true;
  }

  function premul(it, mat) {
    setMatrix(it, it.obj.matrix.clone().premultiply(mat));
  }

  function dropToBed(it) {
    const b = box(it);
    if (Math.abs(b.min.z) > 1e-4) premul(it, new THREE.Matrix4().makeTranslation(0, 0, -b.min.z));
  }

  // rotate/scale around the (bottom) centre
  function around(it, mat) {
    const b = box(it);
    const c = b.getCenter(new THREE.Vector3());
    c.z = b.min.z;
    const m = new THREE.Matrix4()
      .makeTranslation(c.x, c.y, c.z)
      .multiply(mat)
      .multiply(new THREE.Matrix4().makeTranslation(-c.x, -c.y, -c.z));
    premul(it, m);
    dropToBed(it);
  }

  function targets() {
    return selected >= 0 ? [items[selected]] : items;
  }

  function overlaps(r, others) {
    return others.some((o) => r.x0 < o.x1 + GAP && r.x1 + GAP > o.x0 && r.y0 < o.y1 + GAP && r.y1 + GAP > o.y0);
  }

  function rect(b) {
    return { x0: b.min.x, x1: b.max.x, y0: b.min.y, y1: b.max.y };
  }

  function isOutside() {
    return items.some((it) => {
      const b = box(it);
      return b.min.x < -0.01 || b.min.y < -0.01 || b.max.x > bed + 0.01 || b.max.y > bed + 0.01 || b.max.z > bed + 0.01;
    });
  }

  function emit() {
    const outside = isOutside();
    if (selected >= items.length) selected = items.length - 1;
    updateHelper();
    const edit = items.map((it) => ({ src: it.src, m: toM12(it.obj.matrix) }));
    const changed = JSON.stringify(edit.map((e) => [e.src, e.m])) !== startKey;
    const out = {
      edit: changed ? edit : null,
      outside,
      info: info(),
      parts: partsKey(partsMap),
      partsMax: maxExtruder(partsMap),
    };
    if (extra !== undefined) {
      out.extra = extra;
      extra = undefined;
    }
    onchange?.(out);
  }

  // grid for many copies: matrices for the first n spots, block centred on the bed
  function grid(base, b, cols, n) {
    const w = b.max.x - b.min.x;
    const d = b.max.y - b.min.y;
    const rowsUsed = Math.ceil(n / cols);
    const colsUsed = Math.min(cols, n);
    const ox = (bed - (colsUsed * w + (colsUsed - 1) * GAP)) / 2;
    const oy = (bed - (rowsUsed * d + (rowsUsed - 1) * GAP)) / 2;
    const out = [];
    for (let k = 0; k < n; k++) {
      const cx = ox + (k % cols) * (w + GAP);
      const cy = oy + Math.floor(k / cols) * (d + GAP);
      out.push(base.obj.matrix.clone().premultiply(new THREE.Matrix4().makeTranslation(cx - b.min.x, cy - b.min.y, 0)));
    }
    return out;
  }

  function updateHelper() {
    if (selected < 0 || !enabled) {
      helper.visible = false;
      return;
    }
    helper.box.copy(box(items[selected]));
    helper.visible = true;
  }

  function info() {
    const it = items[selected];
    const common = {
      count: items.length,
      canUndo: past.length > 0,
      canRedo: future.length > 0,
      objects: items.map((x) => names.get(x.src) || ''),
    };
    if (!it) return { ...common, selected: -1 };
    const b = box(it);
    const s = new THREE.Vector3();
    it.obj.matrix.decompose(new THREE.Vector3(), new THREE.Quaternion(), s);
    return {
      ...common,
      selected,
      x: (b.min.x + b.max.x) / 2,
      y: (b.min.y + b.max.y) / 2,
      w: b.max.x - b.min.x,
      d: b.max.y - b.min.y,
      h: b.max.z - b.min.z,
      scale: Math.round(((s.x + s.y + s.z) / 3) * 1000) / 10,
      uniform: Math.max(s.x, s.y, s.z) - Math.min(s.x, s.y, s.z) < 1e-3 * Math.max(s.x, s.y, s.z),
    };
  }

  // --- Pointer: select, drag, pick a face ---
  function hit(e) {
    const r = dom.getBoundingClientRect();
    ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ndc, camera);
    const hits = ray.intersectObjects(
      items.map((i) => i.obj),
      true,
    );
    if (!hits.length) {
      // next to it or through a hole: inside the box of the chosen object counts too
      if (selected >= 0 && items[selected]) {
        const wb = box(items[selected]).applyMatrix4(root.matrixWorld);
        if (ray.ray.intersectsBox(wb)) return { index: selected, hit: {} };
      }
      return null;
    }
    let o = hits[0].object;
    while (o && !items.some((i) => i.obj === o)) o = o.parent;
    return { index: items.findIndex((i) => i.obj === o), hit: hits[0] };
  }

  const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
  function bedPoint(e) {
    const r = dom.getBoundingClientRect();
    ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ndc, camera);
    const p = new THREE.Vector3();
    return ray.ray.intersectPlane(plane, p) ? p.applyMatrix4(inv.copy(root.matrixWorld).invert()) : null;
  }

  let drag = null;
  let down = null;
  function onDown(e) {
    if (!enabled || (e.pointerType === 'mouse' && e.button !== 0)) return;
    down = { x: e.clientX, y: e.clientY };
    const h = hit(e);
    if (mode === 'flat') {
      if (h) layFlat(h);
      return;
    }
    if (h && h.index >= 0) {
      selected = h.index;
      const p = bedPoint(e);
      if (p) {
        drag = { last: p, moved: false, id: e.pointerId };
        controls.enabled = false;
        dom.setPointerCapture?.(e.pointerId);
      }
      updateHelper();
      onchange?.({ info: info() });
    }
  }
  function onMove(e) {
    if (!drag) return;
    const p = bedPoint(e);
    if (!p) return;
    const it = items[selected];
    if (!drag.moved) remember();
    premul(it, new THREE.Matrix4().makeTranslation(p.x - drag.last.x, p.y - drag.last.y, 0));
    drag.last = p;
    drag.moved = true;
    updateHelper();
  }
  function onUp(e) {
    if (drag) {
      controls.enabled = true;
      const moved = drag.moved;
      drag = null;
      if (moved) emit();
    } else if (
      enabled &&
      down &&
      Math.hypot(e.clientX - down.x, e.clientY - down.y) < 5 &&
      mode === 'move' &&
      !hit(e)
    ) {
      selected = -1;
      updateHelper();
      onchange?.({ info: info() });
    }
    down = null;
  }
  dom.addEventListener('pointerdown', onDown);
  dom.addEventListener('pointermove', onMove);
  dom.addEventListener('pointerup', onUp);
  dom.addEventListener('pointercancel', onUp);

  function layFlat(h) {
    if (h.index < 0 || !h.hit.face) return;
    const it = items[h.index];
    remember();
    selected = h.index;
    const n = h.hit.face.normal.clone().transformDirection(h.hit.object.matrixWorld);
    // world → bed: (X, Y, Z) → (X, −Z, Y)
    const local = new THREE.Vector3(n.x, -n.z, n.y).normalize();
    const q = new THREE.Quaternion().setFromUnitVectors(local, new THREE.Vector3(0, 0, -1));
    around(it, new THREE.Matrix4().makeRotationFromQuaternion(q));
    mode = 'move';
    emit();
  }

  // --- Befehle ---
  const api = {
    setEnabled(on) {
      enabled = on;
      for (const it of items) it.ghost.visible = on;
      if (!on) {
        mode = 'move';
        selected = -1;
      } else if (items.length === 1) selected = 0;
      updateHelper();
      onchange?.({ info: info() });
    },
    setMode(m) {
      mode = m;
    },
    get mode() {
      return mode;
    },
    rotate(axis, deg) {
      const r = new THREE.Matrix4();
      const a = (deg * Math.PI) / 180;
      if (axis === 'x') r.makeRotationX(a);
      else if (axis === 'y') r.makeRotationY(a);
      else r.makeRotationZ(a);
      remember();
      for (const it of targets()) around(it, r);
      emit();
    },
    scale(percent) {
      const it = items[selected] ?? (items.length === 1 ? items[0] : null);
      if (!it || !(percent > 0)) return;
      const s = new THREE.Vector3();
      it.obj.matrix.decompose(new THREE.Vector3(), new THREE.Quaternion(), s);
      const cur = (s.x + s.y + s.z) / 3;
      remember();
      const f = Math.min(5000, Math.max(1, percent)) / 100 / cur;
      around(it, new THREE.Matrix4().makeScale(f, f, f));
      emit();
    },
    // bring only one axis (bed axes x/y/z) to mm, the others stay
    resize(axis, mm) {
      const it = items[selected] ?? (items.length === 1 ? items[0] : null);
      if (!it || !(mm > 0)) return;
      const b = box(it);
      const k = { x: 'x', y: 'y', z: 'z' }[axis];
      if (!k) return;
      const cur = b.max[k] - b.min[k];
      if (!(cur > 1e-6)) return;
      remember();
      const f = Math.min(50, Math.max(0.01, mm / cur));
      around(it, new THREE.Matrix4().makeScale(k === 'x' ? f : 1, k === 'y' ? f : 1, k === 'z' ? f : 1));
      emit();
    },
    // shrink the chosen (or only) object until it fits on the bed, then centre it. Without a choice and with
    // several objects: every object that is too big shrinks on its own, then all are arranged.
    // Returns the factor of the chosen/only object (1 = already fitted), null if nothing to do.
    fitToBed(margin = MARGIN) {
      const one = items[selected] ?? (items.length === 1 ? items[0] : null);
      const list = one ? [one] : items;
      if (!list.length) return null;
      const fs = list.map((it) => {
        const b = box(it);
        return fitFactor({ w: b.max.x - b.min.x, d: b.max.y - b.min.y, h: b.max.z - b.min.z }, bed, margin);
      });
      if (fs.some((f) => f == null)) return null;
      const placedOk =
        one &&
        (() => {
          const b = box(one);
          return (
            b.min.x >= margin - 0.01 &&
            b.min.y >= margin - 0.01 &&
            b.max.x <= bed - margin + 0.01 &&
            b.max.y <= bed - margin + 0.01
          );
        })();
      if (fs.every((f) => f === 1) && (one ? placedOk : !isOutside())) return 1;
      remember();
      list.forEach((it, k) => {
        if (fs[k] < 1) around(it, new THREE.Matrix4().makeScale(fs[k], fs[k], fs[k]));
      });
      if (one) {
        const b = box(one);
        premul(
          one,
          new THREE.Matrix4().makeTranslation(bed / 2 - (b.min.x + b.max.x) / 2, bed / 2 - (b.min.y + b.max.y) / 2, 0),
        );
        emit();
      } else {
        api.arrange();
        past.pop(); // arrange() remembered again: one undo step for the whole action
      }
      return one ? fs[0] : Math.min(...fs);
    },
    // automatic orientation (Feature 7): turn objects by 3×3 rotations (rows, bed coordinates), each keeps its
    // centre on the bed, one undo step. Objects that overlap after turning are arranged anew. list: [{index, r}]
    turn(list) {
      const todo = list.filter((x) => items[x.index] && x.r);
      if (!todo.length) return false;
      remember();
      for (const { index, r } of todo) {
        const it = items[index];
        const c = box(it).getCenter(new THREE.Vector3());
        around(it, new THREE.Matrix4().set(r[0], r[1], r[2], 0, r[3], r[4], r[5], 0, r[6], r[7], r[8], 0, 0, 0, 0, 1));
        const b = box(it); // keep its place on the bed
        premul(
          it,
          new THREE.Matrix4().makeTranslation(c.x - (b.min.x + b.max.x) / 2, c.y - (b.min.y + b.max.y) / 2, 0),
        );
      }
      const turned = new Set(todo.map((x) => items[x.index]));
      const rects = items.map((it) => rect(box(it)));
      const clash = items.some(
        (a, i) =>
          turned.has(a) &&
          rects.some(
            (r, j) => j !== i && rects[i].x0 < r.x1 && rects[i].x1 > r.x0 && rects[i].y0 < r.y1 && rects[i].y1 > r.y0,
          ),
      );
      if (clash) {
        api.arrange();
        past.pop(); // arrange() remembered again: one undo step for the whole action
      } else emit();
      return true;
    },
    // objects the automatic orientation works on: the chosen one, otherwise all
    targetIndices() {
      return selected >= 0 ? [selected] : items.map((_, i) => i);
    },
    outside() {
      return isOutside();
    },
    state() {
      return { info: info(), outside: isOutside() };
    },
    moveTo(x, y) {
      const it = items[selected];
      if (!it) return;
      remember();
      const b = box(it);
      premul(it, new THREE.Matrix4().makeTranslation(x - (b.min.x + b.max.x) / 2, y - (b.min.y + b.max.y) / 2, 0));
      emit();
    },
    arrange() {
      remember();
      // shelves: largest first, rows from left to right, then everything centred on the bed
      const list = items
        .map((it) => ({ it, b: box(it) }))
        .sort((p, q) => q.b.max.y - q.b.min.y - (p.b.max.y - p.b.min.y));
      let x = 0;
      let y = 0;
      let row = 0;
      const width = bed - 2 * MARGIN;
      const placed = [];
      for (const p of list) {
        const w = p.b.max.x - p.b.min.x;
        const d = p.b.max.y - p.b.min.y;
        if (x > 0 && x + w > width) {
          x = 0;
          y += row + GAP;
          row = 0;
        }
        placed.push({ p, x, y, w, d });
        x += w + GAP;
        row = Math.max(row, d);
      }
      const totalX = Math.max(...placed.map((q) => q.x + q.w));
      const totalY = Math.max(...placed.map((q) => q.y + q.d));
      const ox = (bed - totalX) / 2;
      const oy = (bed - totalY) / 2;
      for (const q of placed) {
        premul(q.p.it, new THREE.Matrix4().makeTranslation(ox + q.x - q.p.b.min.x, oy + q.y - q.p.b.min.y, 0));
      }
      emit();
    },
    center() {
      // all objects centred on the bed together, the gaps stay; one undo step. false: already in the middle
      if (!items.length) return false;
      const all = items.map(box);
      const x0 = Math.min(...all.map((b) => b.min.x));
      const x1 = Math.max(...all.map((b) => b.max.x));
      const y0 = Math.min(...all.map((b) => b.min.y));
      const y1 = Math.max(...all.map((b) => b.max.y));
      const dx = bed / 2 - (x0 + x1) / 2;
      const dy = bed / 2 - (y0 + y1) / 2;
      if (Math.abs(dx) < 0.05 && Math.abs(dy) < 0.05) return false;
      remember();
      const t = new THREE.Matrix4().makeTranslation(dx, dy, 0);
      for (const it of items) premul(it, t);
      emit();
      return true;
    },
    // when opened: a single object goes to the middle of the bed (one undo step); several stay as they are.
    // Returns true if it moved.
    centerSingle() {
      return items.length === 1 && api.center();
    },
    duplicate(count = 1) {
      const base = items[selected] ?? (items.length === 1 ? items[0] : null);
      if (!base) return;
      remember();
      for (let k = 0; k < count && items.length < 100; k++) {
        const b = box(base);
        const w = b.max.x - b.min.x;
        const d = b.max.y - b.min.y;
        const others = items.map((it) => rect(box(it)));
        let spot = null;
        for (let yy = MARGIN; yy + d <= bed - MARGIN && !spot; yy += 2) {
          for (let xx = MARGIN; xx + w <= bed - MARGIN; xx += 2) {
            if (!overlaps({ x0: xx, x1: xx + w, y0: yy, y1: yy + d }, others)) {
              spot = [xx, yy];
              break;
            }
          }
        }
        const [tx, ty] = spot ?? [b.min.x + w + GAP, b.min.y];
        const m = base.obj.matrix
          .clone()
          .premultiply(new THREE.Matrix4().makeTranslation(tx - b.min.x, ty - b.min.y, 0));
        selected = add(base.src, m);
      }
      emit();
    },
    // n copies of the chosen (or only) object: plate 1 as full as possible, the rest on further plates.
    // Returns {perPlate, plates: [count per plate]} or null if nothing fits.
    fill(n) {
      const base = items[selected] ?? (items.length ? items[0] : null);
      n = Math.floor(n);
      if (!base || !(n >= 1)) return null;
      const b = box(base);
      const w = b.max.x - b.min.x;
      const d = b.max.y - b.min.y;
      const cols = Math.floor((bed - 2 * MARGIN + GAP) / (w + GAP));
      const rows = Math.floor((bed - 2 * MARGIN + GAP) / (d + GAP));
      let per = Math.min(MAX_PER_PLATE, cols * rows);
      if (per < 1) return null;
      n = Math.min(n, per * MAX_PLATES);
      remember();
      const counts = [];
      for (let left = n; left > 0; left -= per) counts.push(Math.min(per, left));
      const src = base.src;
      const ms = grid(base, b, cols, counts[0]);
      clear();
      for (const m of ms) add(src, m);
      selected = -1;
      // further plates: same arrangement, the last one with the rest
      const cache = new Map();
      extra = counts.slice(1).map((c) => {
        if (!cache.has(c))
          cache.set(
            c,
            grid(items[0], box(items[0]), cols, c).map((m) => ({ src, m: toM12(m) })),
          );
        return cache.get(c);
      });
      extraNow = extra;
      emit();
      return { perPlate: per, plates: counts };
    },
    undo() {
      if (!past.length) return;
      future.push(snap());
      apply(past.pop());
    },
    redo() {
      if (!future.length) return;
      past.push(snap());
      apply(future.pop());
    },
    // choose an object (list in the panel); -1 = none
    select(i) {
      selected = i >= 0 && i < items.length ? i : -1;
      updateHelper();
      onchange?.({ info: info() });
    },
    // cut: the target is the chosen or only object
    cutTarget() {
      const it = items[selected] ?? (items.length === 1 ? items[0] : null);
      if (!it) return null;
      const b = box(it);
      return { height: b.max.z - b.min.z, bottom: b.min.z };
    },
    cutPreview(z) {
      const it = items[selected] ?? (items.length === 1 ? items[0] : null);
      if (z == null || !it) {
        cutPlane.visible = false;
        return;
      }
      const b = box(it);
      const pad = 6;
      cutPlane.scale.set(b.max.x - b.min.x + 2 * pad, b.max.y - b.min.y + 2 * pad, 1);
      cutPlane.position.set((b.min.x + b.max.x) / 2, (b.min.y + b.max.y) / 2, b.min.z + z);
      cutPlane.visible = true;
    },
    cutObject() {
      const it = items[selected] ?? (items.length === 1 ? items[0] : null);
      return it ? it.obj : null;
    },
    remove() {
      if (selected < 0 || items.length <= 1) return;
      remember();
      drop(items[selected]);
      items.splice(selected, 1);
      selected = -1;
      emit();
    },
    reset() {
      for (const src of [...partsMap.keys()]) {
        partsMap.delete(src);
        rebuildGhosts(src);
      }
      remember();
      load(initial);
      extra = [];
      extraNow = [];
      selected = items.length === 1 ? 0 : -1;
      emit();
    },
    restore(edit) {
      // restore an earlier edit (e.g. after reloading the view)
      clear();
      for (const e of edit) if (tmpl.has(e.src)) add(e.src, fromM12(THREE, e.m));
      emit();
    },
    // objects of the scene (for painting) and the current placement of all objects as an edit
    objects() {
      return items.map((it) => it.obj);
    },
    current() {
      return items.map((it) => ({ src: it.src, m: toM12(it.obj.matrix) }));
    },
    bounds() {
      const b = new THREE.Box3();
      for (const it of items) b.union(box(it));
      return b;
    },
    // --- Parts and height ranges (apply to all copies of the same source) ---
    partsTarget() {
      const it = items[selected] ?? (items.length === 1 ? items[0] : null);
      if (!it) return null;
      const b = box(it);
      const sp = partsMap.get(it.src) || { parts: [], ranges: [] };
      return {
        src: it.src,
        parts: sp.parts,
        ranges: sp.ranges,
        adaptive: sp.adaptive ?? null,
        height: b.max.z - b.min.z,
        w: b.max.x - b.min.x,
        d: b.max.y - b.min.y,
      };
    },
    // new part: centre (or top for text) of the chosen object in its current placement
    addPart(kind, shape, opts = {}) {
      const it = items[selected] ?? (items.length === 1 ? items[0] : null);
      if (!it) return -1;
      const sp = spec(it.src);
      if (sp.parts.length >= MAX_PARTS) return -1;
      const b = box(it);
      const c = b.getCenter(new THREE.Vector3());
      const sz = b.getSize(new THREE.Vector3());
      const base = it.obj.matrix
        .clone()
        .invert()
        .multiply(new THREE.Matrix4().makeTranslation(c.x, c.y, c.z));
      const r1 = (v) => Math.max(1, Math.round(v * 10) / 10);
      let size;
      let off = [0, 0, 0];
      if (shape === 'text') {
        const h = r1(Math.min(sz.x, sz.y) / 4);
        const depth = kind === 'negative' ? 1 : 1.2;
        size = [0, Math.min(h, 20), depth];
        off = [0, 0, kind === 'negative' ? sz.z / 2 - depth + 0.01 : sz.z / 2 - 0.01];
      } else if (kind === 'negative') {
        size = [r1(sz.x / 4), r1(sz.y / 4), r1(sz.z * 1.2)];
      } else {
        size = [r1(sz.x / 2), r1(sz.y / 2), r1(sz.z / 2)];
      }
      const p = {
        kind,
        shape,
        size,
        off,
        rot: 0,
        base: base.toArray().map((v) => Math.round(v * 1e6) / 1e6),
        settings: kind === 'modifier' ? { sparse_infill_density: 100 } : {},
        text: shape === 'text' ? opts.text || 'Text' : '',
        name: opts.name || '',
      };
      if (kind === 'part' && opts.extruder) p.settings.extruder = opts.extruder;
      sp.parts = [...sp.parts, p];
      rebuildGhosts(it.src);
      emit();
      return sp.parts.length - 1;
    },
    // the object the parts panel works on (for finding its holes, lib/holes.js)
    partsObject() {
      return (items[selected] ?? (items.length === 1 ? items[0] : null))?.obj ?? null;
    },
    // "Löcher verstärken": a ring modifier per found hole (lib/holes.js findHoles, bed coordinates) unless one
    // is already there (same centre and axis). Returns {found, added, known, full}.
    addHoleRings(holes, name = () => '') {
      const it = items[selected] ?? (items.length === 1 ? items[0] : null);
      const res = { found: holes.length, added: 0, known: 0, full: 0 };
      if (!it) return res;
      const sp = spec(it.src);
      const om = it.obj.matrix;
      const existing = sp.parts
        .filter((p) => p.kind === 'modifier' && p.shape === 'cylinder')
        .map((p) => {
          const m = om.clone().multiply(partMatrix(THREE, p));
          const c = new THREE.Vector3().applyMatrix4(m);
          const d = new THREE.Vector3(0, 0, p.size[2]).applyMatrix4(m).sub(c);
          return { center: c.toArray(), len: d.length(), dir: d.normalize().toArray() };
        });
      const turn = {
        z: new THREE.Matrix4(),
        x: new THREE.Matrix4().makeRotationY(Math.PI / 2), // cylinder axis Z → X
        y: new THREE.Matrix4().makeRotationX(-Math.PI / 2), // Z → Y
      };
      const inv = om.clone().invert();
      const added = [];
      for (const h of holes) {
        if (isKnown(h, existing)) {
          res.known += 1;
          continue;
        }
        if (sp.parts.length + added.length >= MAX_PARTS) {
          res.full += 1;
          continue;
        }
        const base = inv
          .clone()
          .multiply(new THREE.Matrix4().makeTranslation(...h.center))
          .multiply(turn[h.axis]);
        added.push({
          kind: 'modifier',
          shape: 'cylinder',
          size: [...h.size],
          off: [0, 0, 0],
          rot: 0,
          base: base.toArray().map((v) => Math.round(v * 1e6) / 1e6),
          settings: { ...RING_SETTINGS },
          text: '',
          name: name(h),
        });
      }
      res.added = added.length;
      if (added.length) {
        sp.parts = [...sp.parts, ...added];
        rebuildGhosts(it.src);
        emit();
      }
      return res;
    },
    updatePart(src, k, patch) {
      const sp = partsMap.get(src);
      if (!sp?.parts[k]) return;
      sp.parts = sp.parts.map((p, i) =>
        i === k ? { ...p, ...patch, settings: { ...p.settings, ...(patch.settings || {}) } } : p,
      );
      rebuildGhosts(src);
      emit();
    },
    removePart(src, k) {
      const sp = partsMap.get(src);
      if (!sp) return;
      sp.parts = sp.parts.filter((_, i) => i !== k);
      rebuildGhosts(src);
      emit();
    },
    setRanges(src, ranges) {
      spec(src).ranges = ranges.slice(0, MAX_RANGES);
      emit();
    },
    // adaptive layer height of a source (lib/adaptive.js): {quality} or null = off
    setAdaptive(src, value) {
      spec(src).adaptive = value ? { quality: value.quality } : null;
      emit();
    },
    partsPayload() {
      return payload(THREE, partsMap, (src) => {
        const it = items.find((x) => x.src === src);
        if (!it) return null;
        const b = box(it);
        return { m: it.obj.matrix.clone(), bottom: b.min.z, top: b.max.z };
      });
    },
    dispose() {
      for (const gs of ghostGeo.values()) for (const g of gs) g.dispose();
      for (const m of Object.values(ghostMat)) m.dispose();
      dom.removeEventListener('pointerdown', onDown);
      dom.removeEventListener('pointermove', onMove);
      dom.removeEventListener('pointerup', onUp);
      dom.removeEventListener('pointercancel', onUp);
      root.remove(helper);
      root.remove(cutPlane);
      cutPlane.geometry.dispose();
      cutPlane.material.dispose();
      helper.geometry.dispose();
      helper.material.dispose();
    },
  };
  return api;
}
