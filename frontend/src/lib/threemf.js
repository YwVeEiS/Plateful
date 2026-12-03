// Small 3MF reader for Bambu/Orca projects the Three.js loader fails on:
// there the meshes are in 3D/Objects/*.model, and object ids repeat per file.
// Result as with the Three.js loader: a group with one child per build item (in file order).
// For painting: meshes are not indexed, triangles in file order; geometry.userData.key = "path#id"
// and geometry.userData.paint = {color, supports, seam} (existing painting per triangle, for split triangles
// the most common state) with paint.codes = {layer: Map(triangle → Orca code)} for the split ones.
import { unzipSync, strFromU8 } from 'three/examples/jsm/libs/fflate.module.js';

const MAIN = '3D/3dmodel.model';

function matrix(THREE, attr) {
  const a = (attr || '').trim().split(/\s+/).map(Number);
  if (a.length !== 12 || a.some((v) => !Number.isFinite(v))) return new THREE.Matrix4();
  return new THREE.Matrix4().set(a[0], a[3], a[6], a[9], a[1], a[4], a[7], a[10], a[2], a[5], a[8], a[11], 0, 0, 0, 1);
}

function extruders(files) {
  // filament per object from Metadata/model_settings.config (1-based)
  const out = new Map();
  const raw = files['Metadata/model_settings.config'];
  if (!raw) return out;
  const doc = new DOMParser().parseFromString(strFromU8(raw), 'application/xml');
  for (const o of doc.getElementsByTagName('object')) {
    const m = [...o.children].find((c) => c.tagName === 'metadata' && c.getAttribute('key') === 'extruder');
    if (m) out.set(o.getAttribute('id'), Number(m.getAttribute('value')) || 1);
  }
  return out;
}

const PAINT_ATTRS = { color: 'paint_color', supports: 'paint_supports', seam: 'paint_seam' };
const LEGACY = { color: 'slic3rpe:mmu_segmentation', supports: 'slic3rpe:custom_supports', seam: 'slic3rpe:custom_seam' };

// Orca subdivision tree (hex, reversed order) → most common state by area (roughly)
export function decodePaint(code) {
  if (!code) return 0;
  const nib = [];
  for (let i = code.length - 1; i >= 0; i--) {
    const v = parseInt(code[i], 16);
    if (Number.isNaN(v)) return 0;
    nib.push(v);
  }
  const weight = new Map();
  let pos = 0;
  const walk = (w, depth) => {
    if (pos >= nib.length || depth > 20) return;
    const n = nib[pos++];
    const sides = n & 3;
    if (!sides) {
      let st = n >> 2;
      if (st === 3) st = 3 + (nib[pos++] ?? 0);
      weight.set(st, (weight.get(st) ?? 0) + w);
      return;
    }
    const kids = sides + 1;
    for (let k = 0; k < kids; k++) walk(w / kids, depth + 1);
  };
  walk(1, 0);
  let best = 0;
  let bw = -1;
  for (const [st, w] of weight) {
    if (w > bw) {
      bw = w;
      best = st;
    }
  }
  return best;
}

export function parse3mf(THREE, buf, material) {
  const files = unzipSync(new Uint8Array(buf));
  const docs = new Map();
  const doc = (path) => {
    const key = path.replace(/^\//, '');
    if (!docs.has(key)) {
      const raw = files[key];
      docs.set(key, raw ? new DOMParser().parseFromString(strFromU8(raw), 'application/xml') : null);
    }
    return docs.get(key);
  };
  const geoCache = new Map();

  function objectNode(path, id) {
    const d = doc(path);
    if (!d) return null;
    for (const o of d.getElementsByTagName('object')) if (o.getAttribute('id') === id) return o;
    return null;
  }

  // one geometry per mesh and filament: colour values hang on the geometry, unpainted triangles show the object's filament
  function geometry(node, key, extruder) {
    const ck = `${key}|${extruder}`;
    if (geoCache.has(ck)) return geoCache.get(ck);
    const same = [...geoCache.entries()].find(([k]) => k.startsWith(`${key}|`));
    if (same) {
      const c = same[1] && same[1].clone();
      if (c) c.userData = same[1].userData;
      geoCache.set(ck, c);
      return c;
    }
    const mesh = node.getElementsByTagName('mesh')[0];
    if (!mesh) {
      geoCache.set(ck, null);
      return null;
    }
    const vs = mesh.getElementsByTagName('vertex');
    const pos = new Float32Array(vs.length * 3);
    for (let i = 0; i < vs.length; i++) {
      pos[3 * i] = +vs[i].getAttribute('x');
      pos[3 * i + 1] = +vs[i].getAttribute('y');
      pos[3 * i + 2] = +vs[i].getAttribute('z');
    }
    const ts = mesh.getElementsByTagName('triangle');
    const n = ts.length;
    // not indexed: triangle t lies at 9t…9t+8 (for painting)
    const flat = new Float32Array(n * 9);
    const paint = { color: new Uint8Array(n), supports: new Uint8Array(n), seam: new Uint8Array(n), codes: {} };
    let painted = false;
    for (let i = 0; i < n; i++) {
      const t = ts[i];
      for (let k = 0; k < 3; k++) {
        const v = +t.getAttribute(`v${k + 1}`);
        flat[i * 9 + k * 3] = pos[3 * v];
        flat[i * 9 + k * 3 + 1] = pos[3 * v + 1];
        flat[i * 9 + k * 3 + 2] = pos[3 * v + 2];
      }
      for (const [layer, attr] of Object.entries(PAINT_ATTRS)) {
        const code = t.getAttribute(attr) ?? t.getAttribute(LEGACY[layer]);
        if (code) {
          const st = decodePaint(code);
          paint[layer][i] = layer === 'color' ? Math.min(st, 16) : Math.min(st, 2);
          if (st) painted = true;
          // split triangle: keep the code for the painter (leaves have the low 2 bits 0)
          if (parseInt(code[code.length - 1], 16) & 3) (paint.codes[layer] ??= new Map()).set(i, code);
        }
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(flat, 3));
    g.computeVertexNormals();
    g.userData.key = key.replace(/^\//, '');
    if (painted) g.userData.paint = paint;
    geoCache.set(ck, g);
    return g;
  }

  // object (with components) as a group; mat = material of the top object, extruder = its filament
  function build(path, id, mat, extruder, depth = 0) {
    const node = objectNode(path, id);
    const group = new THREE.Group();
    if (!node || depth > 8) return group;
    const g = geometry(node, `${path}#${id}`, extruder);
    if (g) {
      const mesh = new THREE.Mesh(g, mat);
      mesh.userData.extruder = extruder;
      group.add(mesh);
    }
    const comps = node.getElementsByTagName('component');
    for (const c of comps) {
      if (c.parentNode?.parentNode !== node) continue; // only direct components
      const p = c.getAttribute('p:path') || c.getAttributeNS?.('http://schemas.microsoft.com/3dmanufacturing/production/2015/06', 'path') || path;
      const child = build(p, c.getAttribute('objectid'), mat, extruder, depth + 1);
      child.applyMatrix4(matrix(THREE, c.getAttribute('transform')));
      group.add(child);
    }
    return group;
  }

  const main = doc(MAIN);
  if (!main) throw new Error('3mf without a model');
  const ext = extruders(files);
  const root = new THREE.Group();
  for (const item of main.getElementsByTagName('item')) {
    const id = item.getAttribute('objectid');
    const e = ext.get(id) ?? 1;
    const obj = build(MAIN, id, material(e), e);
    obj.applyMatrix4(matrix(THREE, item.getAttribute('transform')));
    root.add(obj);
  }
  if (!root.children.length) throw new Error('leer');
  return root;
}
