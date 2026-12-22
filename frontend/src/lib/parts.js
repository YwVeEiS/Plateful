// Parts of an object: modifiers (own settings in a region), negative parts (cut-outs),
// additional parts (e.g. raised text in another colour) and height ranges.
// A part is described in bed orientation (size, offset from the object's centre when added) and brought into the
// object's coordinates with `base` (bed → object, recorded when added). If the object is rotated later,
// the part rotates with it.
// For the backend: {"<src>": {parts: [{kind, name, mesh: gzip+Base64 Float32 triangles, settings}], ranges: [...],
// adaptive?: {quality}}} (adaptive layer height, lib/adaptive.js)

export const KINDS = ['modifier', 'negative', 'part'];
export const SHAPES = ['box', 'cylinder', 'sphere', 'text'];
export const MAX_PARTS = 20; // like in the backend
export const MAX_RANGES = 20;

let fontPromise = null;
export function loadFont() {
  // Droid Sans Bold (Apache 2.0, from three.js), reduced to Latin by scripts/subset-font.mjs; load only when text is needed
  fontPromise ??= Promise.all([
    import('three/examples/jsm/loaders/FontLoader.js'),
    import('./fonts/droid_sans_bold.latin.typeface.json?url'),
  ]).then(async ([{ FontLoader }, url]) => new FontLoader().parse(await (await fetch(url.default)).json()));
  return fontPromise;
}

export const MISSING_GLYPH = '\uFFFD'; // �, in the font

// characters the font cannot draw become a visible placeholder instead of silently a '?' (FontLoader's fallback)
export function fitText(text, glyphs) {
  const missing = new Set();
  const out = [...String(text).normalize('NFC')]
    .map((c) => {
      if (c === '\n' || glyphs[c]) return c;
      missing.add(c);
      return MISSING_GLYPH;
    })
    .join('');
  return { text: out, missing: [...missing] };
}

// geometry in bed orientation, centre at the origin (text: centre of the base, lies on z = 0)
export async function shapeGeometry(THREE, p) {
  const [x, y, z] = p.size;
  if (p.shape === 'cylinder') {
    const g = new THREE.CylinderGeometry(0.5, 0.5, 1, 48);
    g.rotateX(Math.PI / 2);
    g.scale(x, y, z);
    return g;
  }
  if (p.shape === 'sphere') {
    const g = new THREE.SphereGeometry(0.5, 40, 20);
    g.scale(x, y, z);
    return g;
  }
  if (p.shape === 'text') {
    const font = await loadFont();
    const { TextGeometry } = await import('three/examples/jsm/geometries/TextGeometry.js');
    const { text, missing } = fitText(p.text || ' ', font.data.glyphs);
    if (missing.length)
      console.warn(`text part: no glyph for ${missing.map((c) => `"${c}"`).join(', ')}, drawn as ${MISSING_GLYPH}`);
    const g = new TextGeometry(text, {
      font,
      size: Math.max(1, p.size[1]),
      depth: Math.max(0.2, z),
      curveSegments: 6,
      bevelEnabled: false,
    });
    g.computeBoundingBox();
    const b = g.boundingBox;
    g.translate(-(b.min.x + b.max.x) / 2, -(b.min.y + b.max.y) / 2, 0);
    return g;
  }
  const g = new THREE.BoxGeometry(1, 1, 1);
  g.scale(x, y, z);
  return g;
}

// placement of the part in the object: base · offset (· rotation about Z)
export function partMatrix(THREE, p) {
  const m = new THREE.Matrix4().fromArray(p.base);
  const t = new THREE.Matrix4().makeTranslation(p.off[0], p.off[1], p.off[2]);
  const r = new THREE.Matrix4().makeRotationZ(((p.rot || 0) * Math.PI) / 180);
  return m.multiply(t).multiply(r);
}

export async function partGeometry(THREE, p) {
  const g = await shapeGeometry(THREE, p);
  g.applyMatrix4(partMatrix(THREE, p));
  return g;
}

const COLORS = { modifier: '#ffcc00', negative: '#ff3b30', part: '#0a84ff' };
export function partMaterial(THREE, kind) {
  return new THREE.MeshStandardMaterial({
    color: COLORS[kind] || '#888',
    transparent: true,
    opacity: kind === 'part' ? 0.85 : 0.4,
    depthWrite: kind === 'part',
    roughness: 0.6,
    side: THREE.DoubleSide,
  });
}

async function pack(floats) {
  const { packLayer } = await import('./painter.js');
  return packLayer(new Uint8Array(floats.buffer, floats.byteOffset, floats.byteLength));
}

// don't let a part reach below the object's bottom: Orca crashes otherwise (even at 0.01 mm).
// with place.top not above it either (cut-outs and ranges: Orca counts them towards the height otherwise).
// place: {m: placement of the object on the bed (Matrix4), bottom/top: bottom and top in bed z}
export function clampBottom(THREE, g, place) {
  const inv = place.m.clone().invert();
  const pos = g.attributes.position;
  const v = new THREE.Vector3();
  for (let i = 0; i < pos.count; i++) {
    v.fromBufferAttribute(pos, i).applyMatrix4(place.m);
    const z = Math.min(Math.max(v.z, place.bottom), place.top ?? Infinity);
    if (z !== v.z) {
      v.z = z;
      v.applyMatrix4(inv);
      pos.setXYZ(i, v.x, v.y, v.z);
    }
  }
}

// for the slice job: map src → {parts, ranges}; placeOf(src) → {m, bottom} or null
export async function payload(THREE, map, placeOf = () => null) {
  const out = {};
  for (const [src, spec] of map) {
    if (!spec.parts.length && !spec.ranges.length && !spec.adaptive) continue;
    const parts = [];
    for (const p of spec.parts) {
      const g = await partGeometry(THREE, p);
      const flat = g.index ? g.toNonIndexed() : g;
      const place = placeOf(src);
      if (place) clampBottom(THREE, flat, p.kind === 'part' ? { ...place, top: undefined } : place);
      parts.push({
        kind: p.kind,
        name: p.name || '',
        mesh: await pack(new Float32Array(flat.attributes.position.array)),
        settings: settingsFor(p),
      });
      g.dispose();
      if (flat !== g) flat.dispose();
    }
    const ranges = spec.ranges.map((r) => ({ min_z: r.min_z, max_z: r.max_z, settings: { ...r.settings } }));
    out[String(src)] = { parts, ranges, ...(spec.adaptive ? { adaptive: { ...spec.adaptive } } : {}) };
  }
  return Object.keys(out).length ? out : null;
}

function settingsFor(p) {
  const s = {};
  if (p.kind === 'negative') return s;
  for (const [k, v] of Object.entries(p.settings || {})) if (v !== '' && v != null) s[k] = v;
  if (p.kind === 'part') return s.extruder ? { extruder: s.extruder } : {};
  return s;
}

// key for "something changed" (slice again)
export function partsKey(map) {
  const o = [];
  for (const [src, spec] of map) {
    if (spec.parts.length || spec.ranges.length || spec.adaptive) o.push([src, spec]);
  }
  return o.length ? JSON.stringify(o) : '';
}

// highest used filament number (for more filaments in the job)
export function maxExtruder(map) {
  let n = 0;
  for (const spec of map.values()) {
    for (const p of spec.parts) if (p.kind !== 'negative') n = Math.max(n, Number(p.settings?.extruder) || 0);
    for (const r of spec.ranges) n = Math.max(n, Number(r.settings?.extruder) || 0);
  }
  return n;
}
