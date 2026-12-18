// Small 3MF reader for Bambu/Orca projects the Three.js loader fails on:
// there the meshes are in 3D/Objects/*.model, and object ids repeat per file.
// Result as with the Three.js loader: a group with one child per build item (in file order).
// For painting: meshes are not indexed, triangles in file order; geometry.userData.key = "path#id"
// and geometry.userData.paint = {color, supports, seam} (existing painting per triangle, for split triangles
// the most common state) with paint.codes = {layer: Map(triangle → Orca code)} for the split ones.
//
// Two steps, so the heavy one can run in a worker (load3mf): read3mf (zip and XML → plain arrays, no Three.js,
// no DOM) and build3mf (arrays → Three.js objects). The XML is scanned as text instead of building a DOM:
// projects with millions of triangles would otherwise take many seconds and a lot of memory.
// With `items` only those build items are read (the plate shown); the others stay empty groups, so the
// indices still match the file.
import { unzipSync, strFromU8 } from 'three/examples/jsm/libs/fflate.module.js';

const MAIN = '3D/3dmodel.model';
const IDENT = [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0];

function m12(text) {
  const a = (text || '').trim().split(/\s+/).map(Number);
  return a.length === 12 && a.every((v) => Number.isFinite(v)) ? a : IDENT;
}

// attribute by name (with or without namespace prefix when `anyPrefix`)
const attrRes = new Map();
function attr(a, name, anyPrefix = false) {
  const k = `${name}|${anyPrefix}`;
  let re = attrRes.get(k);
  if (!re) {
    const n = name.replace(/[.:]/g, (c) => `\\${c}`);
    re = new RegExp(`(?:^|\\s)${anyPrefix ? '(?:[\\w.-]+:)?' : ''}${n}\\s*=\\s*"([^"]*)"`);
    attrRes.set(k, re);
  }
  const m = re.exec(a);
  return m ? m[1] : null;
}

function extruders(text) {
  // filament per object from Metadata/model_settings.config (1-based); only the object's own value, not its parts'
  const out = new Map();
  if (!text) return out;
  const re = /<object\b([^>]*)>([\s\S]*?)<\/object>/g;
  let m;
  while ((m = re.exec(text))) {
    const id = attr(m[1], 'id');
    const own = m[2].replace(/<part\b[\s\S]*?<\/part>/g, '');
    const md = /<metadata\b([^>]*\bkey\s*=\s*"extruder"[^>]*)>/.exec(own);
    if (id != null && md) out.set(id, Number(attr(md[1], 'value')) || 1);
  }
  return out;
}

const PAINT_ATTRS = { color: 'paint_color', supports: 'paint_supports', seam: 'paint_seam' };
const LEGACY = {
  color: 'slic3rpe:mmu_segmentation',
  supports: 'slic3rpe:custom_supports',
  seam: 'slic3rpe:custom_seam',
};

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

// objects of one model file: id → {start, end} (text between <object> and </object>) or {body: ''}
function indexObjects(text) {
  const out = new Map();
  const re = /<object\b([^>]*)>/g;
  let m;
  while ((m = re.exec(text))) {
    const id = attr(m[1], 'id');
    if (m[1].trimEnd().endsWith('/')) {
      if (!out.has(id)) out.set(id, { body: '' });
      continue;
    }
    const start = re.lastIndex;
    let end = text.indexOf('</object>', start);
    if (end < 0) end = text.length;
    if (!out.has(id)) out.set(id, { start, end });
    re.lastIndex = end;
  }
  return { text, objects: out };
}

const VERTEX_FAST = /^\s*x\s*=\s*"([^"]*)"\s+y\s*=\s*"([^"]*)"\s+z\s*=\s*"([^"]*)"/;
const TRI_FAST = /^\s*v1\s*=\s*"(\d+)"\s+v2\s*=\s*"(\d+)"\s+v3\s*=\s*"(\d+)"/;

// mesh of an object body → flat positions (not indexed), face normals, painting
function readMesh(body) {
  const ms = body.indexOf('<mesh');
  if (ms < 0) return null;
  let me = body.indexOf('</mesh>', ms);
  if (me < 0) me = body.length;
  const text = body.slice(ms, me);

  const verts = [];
  const vre = /<vertex\b([^>]*)>/g;
  let m;
  while ((m = vre.exec(text))) {
    const f = VERTEX_FAST.exec(m[1]);
    if (f) verts.push(+f[1], +f[2], +f[3]);
    else verts.push(+attr(m[1], 'x'), +attr(m[1], 'y'), +attr(m[1], 'z'));
  }
  const vs = new Float64Array(verts);

  const idx = [];
  const painted = []; // triangle, attribute text: triangles with painting
  const tre = /<triangle\b([^>]*)>/g;
  while ((m = tre.exec(text))) {
    const a = m[1];
    const f = TRI_FAST.exec(a);
    if (f) idx.push(+f[1], +f[2], +f[3]);
    else idx.push(+attr(a, 'v1'), +attr(a, 'v2'), +attr(a, 'v3'));
    if (a.includes('paint_') || a.includes('slic3rpe:')) painted.push(idx.length / 3 - 1, a);
  }
  const n = idx.length / 3;
  const pos = new Float32Array(n * 9);
  const nor = new Float32Array(n * 9);
  for (let i = 0; i < n; i++) {
    const a = 3 * idx[3 * i];
    const b = 3 * idx[3 * i + 1];
    const c = 3 * idx[3 * i + 2];
    const o = 9 * i;
    pos[o] = vs[a];
    pos[o + 1] = vs[a + 1];
    pos[o + 2] = vs[a + 2];
    pos[o + 3] = vs[b];
    pos[o + 4] = vs[b + 1];
    pos[o + 5] = vs[b + 2];
    pos[o + 6] = vs[c];
    pos[o + 7] = vs[c + 1];
    pos[o + 8] = vs[c + 2];
    // face normal (what computeVertexNormals gives for a non-indexed mesh)
    const ux = pos[o + 3] - pos[o];
    const uy = pos[o + 4] - pos[o + 1];
    const uz = pos[o + 5] - pos[o + 2];
    const wx = pos[o + 6] - pos[o];
    const wy = pos[o + 7] - pos[o + 1];
    const wz = pos[o + 8] - pos[o + 2];
    let nx = uy * wz - uz * wy;
    let ny = uz * wx - ux * wz;
    let nz = ux * wy - uy * wx;
    const l = Math.hypot(nx, ny, nz) || 1;
    nx /= l;
    ny /= l;
    nz /= l;
    for (let k = 0; k < 9; k += 3) {
      nor[o + k] = nx;
      nor[o + k + 1] = ny;
      nor[o + k + 2] = nz;
    }
  }

  let paint = null;
  if (painted.length) {
    const p = { color: new Uint8Array(n), supports: new Uint8Array(n), seam: new Uint8Array(n), codes: {} };
    let any = false;
    for (let j = 0; j < painted.length; j += 2) {
      const i = painted[j];
      const a = painted[j + 1];
      for (const [layer, name] of Object.entries(PAINT_ATTRS)) {
        const code = attr(a, name) ?? attr(a, LEGACY[layer]);
        if (!code) continue;
        const st = decodePaint(code);
        p[layer][i] = layer === 'color' ? Math.min(st, 16) : Math.min(st, 2);
        if (st) any = true;
        // split triangle: keep the code for the painter (leaves have the low 2 bits 0)
        if (parseInt(code[code.length - 1], 16) & 3) (p.codes[layer] ??= new Map()).set(i, code);
      }
    }
    if (any) paint = p;
  }
  return { pos, nor, paint };
}

/**
 * Read a 3MF into plain data (runs in a worker too).
 * items: indices of the build items to read (null = all).
 * Result: {items: [node | null], meshes: Map(key → {pos, nor, paint})},
 * node = {m: [12], extruder, mesh: key | null, children: [{m, node}]}.
 */
export function read3mf(buf, { items = null } = {}) {
  const zip = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
  // only unpack what is needed (a project can hold hundreds of MB of other plates)
  const names = new Set();
  unzipSync(zip, { filter: (f) => (names.add(f.name), false) });
  const entry = (name) => (names.has(name) ? unzipSync(zip, { filter: (f) => f.name === name })[name] : null);

  const docs = new Map();
  const doc = (path) => {
    const key = path.replace(/^\//, '');
    if (!docs.has(key)) {
      const raw = entry(key);
      docs.set(key, raw ? indexObjects(strFromU8(raw)) : null);
    }
    return docs.get(key);
  };
  const main = doc(MAIN);
  if (!main) throw new Error('3mf without a model');
  const settings = entry('Metadata/model_settings.config');
  const ext = extruders(settings ? strFromU8(settings) : '');
  const meshes = new Map();

  // object (with components); extruder = filament of the top object
  function build(path, id, extruder, depth = 0) {
    const node = { extruder, mesh: null, children: [] };
    const d = doc(path);
    const o = d?.objects.get(id);
    if (!o || depth > 8) return node;
    const body = o.body ?? d.text.slice(o.start, o.end);
    const key = `${path}#${id}`.replace(/^\//, '');
    if (!meshes.has(key)) meshes.set(key, readMesh(body));
    if (meshes.get(key)) node.mesh = key;
    const cre = /<component\b([^>]*)>/g;
    let m;
    while ((m = cre.exec(body))) {
      const p = attr(m[1], 'path', true) || path;
      node.children.push({
        m: m12(attr(m[1], 'transform')),
        node: build(p, attr(m[1], 'objectid'), extruder, depth + 1),
      });
    }
    return node;
  }

  const want = items ? new Set(items) : null;
  const out = [];
  const ire = /<item\b([^>]*)>/g;
  let m;
  while ((m = ire.exec(main.text))) {
    const index = out.length;
    if (want && !want.has(index)) {
      out.push(null);
      continue;
    }
    const id = attr(m[1], 'objectid');
    const e = ext.get(id) ?? 1;
    const node = build(MAIN, id, e);
    node.m = m12(attr(m[1], 'transform'));
    out.push(node);
  }
  if (!out.length) throw new Error('leer');
  return { items: out, meshes };
}

function matrix(THREE, a) {
  return new THREE.Matrix4().set(a[0], a[3], a[6], a[9], a[1], a[4], a[7], a[10], a[2], a[5], a[8], a[11], 0, 0, 0, 1);
}

/** Data from read3mf → Three.js group (one child per build item; items not read are empty groups). */
export function build3mf(THREE, data, material) {
  // one geometry per mesh and filament: colour values hang on the geometry, unpainted triangles show the object's filament
  const geoCache = new Map();
  function geometry(key, extruder) {
    const ck = `${key}|${extruder}`;
    if (geoCache.has(ck)) return geoCache.get(ck);
    const same = [...geoCache.entries()].find(([k]) => k.startsWith(`${key}|`));
    let g;
    if (same) {
      g = same[1].clone();
      g.userData = same[1].userData;
    } else {
      const d = data.meshes.get(key);
      g = new THREE.BufferGeometry();
      g.setAttribute('position', new THREE.BufferAttribute(d.pos, 3));
      g.setAttribute('normal', new THREE.BufferAttribute(d.nor, 3));
      g.userData.key = key;
      if (d.paint) g.userData.paint = d.paint;
    }
    geoCache.set(ck, g);
    return g;
  }
  function build(node, mat) {
    const group = new THREE.Group();
    if (node.mesh) {
      const mesh = new THREE.Mesh(geometry(node.mesh, node.extruder), mat);
      mesh.userData.extruder = node.extruder;
      group.add(mesh);
    }
    for (const c of node.children) {
      const child = build(c.node, mat);
      child.applyMatrix4(matrix(THREE, c.m));
      group.add(child);
    }
    return group;
  }
  const root = new THREE.Group();
  for (const node of data.items) {
    if (!node) {
      root.add(new THREE.Group());
      continue;
    }
    const obj = build(node, material(node.extruder));
    obj.applyMatrix4(matrix(THREE, node.m));
    root.add(obj);
  }
  return root;
}

export function parse3mf(THREE, buf, material, opts) {
  return build3mf(THREE, read3mf(buf, opts), material);
}

// read in a worker (the page stays responsive); without workers on the spot
function readInWorker(buf, opts) {
  return new Promise((resolve, reject) => {
    let w;
    try {
      w = new Worker(new URL('./threemf.worker.js', import.meta.url), { type: 'module' });
    } catch (e) {
      reject(Object.assign(e, { noWorker: true }));
      return;
    }
    w.onmessage = (e) => {
      w.terminate();
      if (e.data.error) reject(new Error(e.data.error));
      else resolve(e.data.data);
    };
    w.onerror = (e) => {
      w.terminate();
      e.preventDefault?.();
      reject(Object.assign(new Error(e.message || 'worker'), { noWorker: true }));
    };
    w.postMessage({ buf, opts });
  });
}

export async function load3mf(THREE, buf, material, opts) {
  let data;
  try {
    data = await readInWorker(buf, opts);
  } catch (e) {
    if (!e.noWorker) throw e;
    data = read3mf(buf, opts);
  }
  return build3mf(THREE, data, material);
}
