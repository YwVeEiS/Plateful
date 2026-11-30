// Teile eines Objekts: Modifikatoren (eigene Einstellungen in einem Bereich), negative Teile (Aussparungen),
// zusätzliche Teile (z. B. erhabener Text in anderer Farbe) und Höhenbereiche.
// Ein Teil wird in Bett-Ausrichtung beschrieben (Größe, Versatz zur Mitte des Objekts beim Anlegen) und mit `base`
// (Bett → Objekt, beim Anlegen festgehalten) in die Koordinaten des Objekts gebracht. Dreht man das Objekt später,
// dreht sich das Teil mit.
// Für das Backend: {"<src>": {parts: [{kind, name, mesh: gzip+Base64 Float32-Dreiecke, settings}], ranges: [...]}}

export const KINDS = ['modifier', 'negative', 'part'];
export const SHAPES = ['box', 'cylinder', 'sphere', 'text'];
export const MAX_PARTS = 20; // wie im Backend
export const MAX_RANGES = 20;

let fontPromise = null;
export function loadFont() {
  // Droid Sans Bold (Apache 2.0, aus three.js), mit Umlauten; erst laden, wenn Text gebraucht wird
  fontPromise ??= Promise.all([
    import('three/examples/jsm/loaders/FontLoader.js'),
    import('three/examples/fonts/droid/droid_sans_bold.typeface.json?url'),
  ]).then(async ([{ FontLoader }, url]) => new FontLoader().parse(await (await fetch(url.default)).json()));
  return fontPromise;
}

// Geometrie in Bett-Ausrichtung, Mitte im Ursprung (Text: Mitte der Grundfläche, liegt auf z = 0)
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
    const g = new TextGeometry(p.text || ' ', { font, size: Math.max(1, p.size[1]), depth: Math.max(0.2, z), curveSegments: 6, bevelEnabled: false });
    g.computeBoundingBox();
    const b = g.boundingBox;
    g.translate(-(b.min.x + b.max.x) / 2, -(b.min.y + b.max.y) / 2, 0);
    return g;
  }
  const g = new THREE.BoxGeometry(1, 1, 1);
  g.scale(x, y, z);
  return g;
}

// Lage des Teils im Objekt: base · Versatz (· Drehung um Z)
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
    color: COLORS[kind] || '#888', transparent: true, opacity: kind === 'part' ? 0.85 : 0.4,
    depthWrite: kind === 'part', roughness: 0.6, side: THREE.DoubleSide,
  });
}

async function pack(floats) {
  const { packLayer } = await import('./painter.js');
  return packLayer(new Uint8Array(floats.buffer, floats.byteOffset, floats.byteLength));
}

// Teil nicht unter die Unterseite des Objekts reichen lassen: Orca stürzt sonst ab (auch bei 0,01 mm).
// Mit place.top auch nicht darüber (Aussparungen und Bereiche: Orca zählt sie sonst zur Höhe).
// place: {m: Lage des Objekts auf dem Bett (Matrix4), bottom/top: Unter- und Oberseite in Bett-z}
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

// Für den Slice-Auftrag: map src → {parts, ranges}; placeOf(src) → {m, bottom} oder null
export async function payload(THREE, map, placeOf = () => null) {
  const out = {};
  for (const [src, spec] of map) {
    if (!spec.parts.length && !spec.ranges.length) continue;
    const parts = [];
    for (const p of spec.parts) {
      const g = await partGeometry(THREE, p);
      const flat = g.index ? g.toNonIndexed() : g;
      const place = placeOf(src);
      if (place) clampBottom(THREE, flat, p.kind === 'part' ? { ...place, top: undefined } : place);
      parts.push({ kind: p.kind, name: p.name || '', mesh: await pack(new Float32Array(flat.attributes.position.array)),
        settings: settingsFor(p) });
      g.dispose();
      if (flat !== g) flat.dispose();
    }
    const ranges = spec.ranges.map((r) => ({ min_z: r.min_z, max_z: r.max_z, settings: { ...r.settings } }));
    out[String(src)] = { parts, ranges };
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

// Schlüssel für „hat sich etwas geändert“ (neu slicen)
export function partsKey(map) {
  const o = [];
  for (const [src, spec] of map) {
    if (spec.parts.length || spec.ranges.length) o.push([src, spec]);
  }
  return o.length ? JSON.stringify(o) : '';
}

// höchste benutzte Filament-Nummer (für weitere Filamente im Auftrag)
export function maxExtruder(map) {
  let n = 0;
  for (const spec of map.values()) {
    for (const p of spec.parts) if (p.kind !== 'negative') n = Math.max(n, Number(p.settings?.extruder) || 0);
    for (const r of spec.ranges) n = Math.max(n, Number(r.settings?.extruder) || 0);
  }
  return n;
}
