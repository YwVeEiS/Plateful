// Schneiden: ein Objekt waagerecht bei Höhe z teilen, Schnittflächen schließen, als neue 3MF schreiben.
// Läuft im Browser (Orca kann über die Kommandozeile nicht schneiden). Eingabe sind Dreiecke in Bettkoordinaten
// (mm, Z oben). Unteres Teil bleibt stehen, oberes wird umgedreht (Schnittfläche nach unten) und daneben gestellt.
import { zipSync, strToU8 } from 'three/examples/jsm/libs/fflate.module.js';

const KEY = 1e4; // Punkte auf 0,1 µm zusammenführen

/** Alle Dreiecke eines Objekts (auch Kinder) in Koordinaten von `root` als flaches Float32Array (9 Zahlen je Dreieck). */
export function trianglesOf(THREE, obj, root) {
  const inv = new THREE.Matrix4().copy(root.matrixWorld).invert();
  const out = [];
  const v = new THREE.Vector3();
  obj.updateMatrixWorld(true);
  obj.traverse((m) => {
    if (!m.isMesh || !m.geometry?.attributes?.position) return;
    const mat = new THREE.Matrix4().multiplyMatrices(inv, m.matrixWorld);
    const pos = m.geometry.attributes.position;
    const idx = m.geometry.index;
    const n = idx ? idx.count : pos.count;
    for (let i = 0; i < n; i++) {
      v.fromBufferAttribute(pos, idx ? idx.getX(i) : i).applyMatrix4(mat);
      out.push(v.x, v.y, v.z);
    }
  });
  return new Float32Array(out);
}

// Schnittpunkt der Kante a–b mit z = h; die Endpunkte werden sortiert, damit beide Nachbardreiecke
// genau denselben Punkt bekommen (sonst schließen sich die Schnittlinien nicht).
function cross(a, b, h) {
  if (a[0] > b[0] || (a[0] === b[0] && (a[1] > b[1] || (a[1] === b[1] && a[2] > b[2])))) [a, b] = [b, a];
  const t = (h - a[2]) / (b[2] - a[2]);
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, h];
}

function key(p) {
  return `${Math.round(p[0] * KEY)},${Math.round(p[1] * KEY)}`;
}

/** Dreiecke bei z = h teilen. Liefert {lower, upper} (flache Arrays) und die Schnittstrecken. */
export function splitAt(pos, h) {
  // Ecken genau auf der Ebene vermeiden
  for (let i = 2; i < pos.length; i += 3) {
    if (Math.abs(pos[i] - h) < 1e-6) {
      h += 2e-5;
      i = -1;
    }
  }
  const lower = [];
  const upper = [];
  const segs = [];
  for (let i = 0; i < pos.length; i += 9) {
    const p = [
      [pos[i], pos[i + 1], pos[i + 2]],
      [pos[i + 3], pos[i + 4], pos[i + 5]],
      [pos[i + 6], pos[i + 7], pos[i + 8]],
    ];
    const below = p.map((q) => q[2] < h);
    const nb = below.filter(Boolean).length;
    if (nb === 3) {
      lower.push(...p[0], ...p[1], ...p[2]);
      continue;
    }
    if (nb === 0) {
      upper.push(...p[0], ...p[1], ...p[2]);
      continue;
    }
    // die eine Ecke, die allein auf ihrer Seite liegt, nach vorn drehen (Umlaufsinn bleibt)
    const lone = nb === 1 ? below.indexOf(true) : below.indexOf(false);
    const a = p[lone];
    const b = p[(lone + 1) % 3];
    const c = p[(lone + 2) % 3];
    const ab = cross(a, b, h);
    const ac = cross(a, c, h);
    const single = [...a, ...ab, ...ac]; // Dreieck auf der Seite der einzelnen Ecke
    const quad = [...ab, ...b, ...c, ...ab, ...c, ...ac]; // Viereck auf der anderen Seite
    if (nb === 1) {
      lower.push(...single);
      upper.push(...quad);
    } else {
      upper.push(...single);
      lower.push(...quad);
    }
    segs.push([ab, ac]);
  }
  return { lower, upper, segs, h };
}

/** Schnittstrecken zu geschlossenen Linienzügen verbinden. Offene Reste (undichtes Netz) zählen als `open`. */
export function loops(segs) {
  const pts = new Map();
  const adj = new Map();
  const link = (a, b) => {
    if (!adj.has(a)) adj.set(a, []);
    adj.get(a).push(b);
  };
  for (const [p, q] of segs) {
    const a = key(p);
    const b = key(q);
    if (a === b) continue;
    pts.set(a, p);
    pts.set(b, q);
    link(a, b);
    link(b, a);
  }
  const out = [];
  let open = 0;
  const take = (a, b) => {
    const l = adj.get(a);
    l.splice(l.indexOf(b), 1);
    const r = adj.get(b);
    r.splice(r.indexOf(a), 1);
  };
  for (const start of adj.keys()) {
    while (adj.get(start).length) {
      const ring = [start];
      let cur = start;
      let next = adj.get(start)[0];
      take(cur, next);
      while (next !== start) {
        ring.push(next);
        cur = next;
        const cand = adj.get(cur);
        if (!cand.length) break;
        next = cand[0];
        take(cur, next);
      }
      if (next === start && ring.length >= 3) out.push(ring.map((k) => [pts.get(k)[0], pts.get(k)[1]]));
      else open += 1;
    }
  }
  return { rings: out, open };
}

function area(r) {
  let s = 0;
  for (let i = 0, j = r.length - 1; i < r.length; j = i++) s += (r[j][0] - r[i][0]) * (r[j][1] + r[i][1]);
  return s / 2; // > 0: gegen den Uhrzeigersinn
}

function inside(pt, r) {
  let c = false;
  for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
    const [xi, yi] = r[i];
    const [xj, yj] = r[j];
    if (yi > pt[1] !== yj > pt[1] && pt[0] < ((xj - xi) * (pt[1] - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
}

/** Deckel aus den Linienzügen: Außenkonturen mit ihren Löchern triangulieren (Earcut aus three.js).
 *  up = true: Fläche zeigt nach oben (Deckel des unteren Teils). */
export function cap(THREE, rings, h, up) {
  const rs = rings.filter((r) => Math.abs(area(r)) > 1e-8);
  const depth = rs.map((r, i) => rs.reduce((n, o, j) => n + (j !== i && inside(r[0], o) ? 1 : 0), 0));
  const out = [];
  rs.forEach((outer, i) => {
    if (depth[i] % 2) return; // Loch
    const holes = rs.filter((r, j) => depth[j] === depth[i] + 1 && inside(r[0], outer));
    const ccw = (r, want) => (area(r) > 0 === want ? r : [...r].reverse());
    const contour = ccw(outer, true).map(([x, y]) => new THREE.Vector2(x, y));
    const hs = holes.map((r) => ccw(r, false).map(([x, y]) => new THREE.Vector2(x, y)));
    const all = [...contour, ...hs.flat()];
    for (const [a, b, c] of THREE.ShapeUtils.triangulateShape(contour, hs)) {
      const [p, q, s] = up ? [all[a], all[b], all[c]] : [all[a], all[c], all[b]];
      // Earcut liefert je nach Eingabe beide Umlaufsinne: auf die gewünschte Richtung bringen
      const z = (q.x - p.x) * (s.y - p.y) - (q.y - p.y) * (s.x - p.x);
      const t = (z > 0) === up ? [p, q, s] : [p, s, q];
      for (const v of t) out.push(v.x, v.y, h);
    }
  });
  return out;
}

/** Ganzer Schnitt: {lower, upper} als flache Arrays (mit Deckeln), dazu Anzahl Konturen und offene Reste. */
export function cutMesh(THREE, pos, z) {
  const s = splitAt(pos, z);
  const { rings, open } = loops(s.segs);
  const lower = s.lower.concat(cap(THREE, rings, s.h, true));
  const upper = s.upper.concat(cap(THREE, rings, s.h, false));
  return { lower: new Float32Array(lower), upper: new Float32Array(upper), rings: rings.length, open };
}

function bounds(pos) {
  const min = [Infinity, Infinity, Infinity];
  const max = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < pos.length; i += 3) {
    for (let k = 0; k < 3; k++) {
      if (pos[i + k] < min[k]) min[k] = pos[i + k];
      if (pos[i + k] > max[k]) max[k] = pos[i + k];
    }
  }
  return { min, max };
}

/** Oberes Teil umdrehen (180° um X): Schnittfläche nach unten. */
export function flipX(pos) {
  const out = new Float32Array(pos.length);
  for (let i = 0; i < pos.length; i += 3) {
    out[i] = pos[i];
    out[i + 1] = -pos[i + 1];
    out[i + 2] = -pos[i + 2];
  }
  return out;
}

/** Teile auf dem Bett nebeneinander stellen: [{name, pos}] → [{name, pos (um die eigene Mitte unten), m}]. */
export function layout(parts, bed, gap = 10) {
  const bs = parts.map((p) => bounds(p.pos));
  const total = bs.reduce((s, b) => s + (b.max[0] - b.min[0]), 0) + gap * (parts.length - 1);
  let x = (bed - total) / 2;
  return parts.map((p, i) => {
    const b = bs[i];
    const cx = (b.min[0] + b.max[0]) / 2;
    const cy = (b.min[1] + b.max[1]) / 2;
    const local = new Float32Array(p.pos.length);
    for (let k = 0; k < p.pos.length; k += 3) {
      local[k] = p.pos[k] - cx;
      local[k + 1] = p.pos[k + 1] - cy;
      local[k + 2] = p.pos[k + 2] - b.min[2];
    }
    const w = b.max[0] - b.min[0];
    const m = [1, 0, 0, 0, 1, 0, 0, 0, 1, x + w / 2, bed / 2, 0];
    x += w + gap;
    return { name: p.name, pos: local, m };
  });
}

function num(v) {
  const s = (Math.round(v * 1e5) / 1e5).toString();
  return s === '-0' ? '0' : s;
}

/** 3MF (Kern-Format) mit je einem Objekt und Build-Item pro Teil. */
export function write3mf(parts) {
  let objects = '';
  let items = '';
  parts.forEach((p, i) => {
    const map = new Map();
    const verts = [];
    const tris = [];
    for (let k = 0; k < p.pos.length; k += 9) {
      const ids = [0, 3, 6].map((o) => {
        const kx = `${num(p.pos[k + o])} ${num(p.pos[k + o + 1])} ${num(p.pos[k + o + 2])}`;
        let id = map.get(kx);
        if (id === undefined) {
          id = verts.length;
          map.set(kx, id);
          verts.push(kx.split(' '));
        }
        return id;
      });
      if (ids[0] !== ids[1] && ids[1] !== ids[2] && ids[0] !== ids[2]) tris.push(ids);
    }
    const vx = verts.map(([x, y, z]) => `<vertex x="${x}" y="${y}" z="${z}"/>`).join('');
    const tx = tris.map(([a, b, c]) => `<triangle v1="${a}" v2="${b}" v3="${c}"/>`).join('');
    const safe = String(p.name).replace(/[<>&"]/g, '').slice(0, 80) || `Teil ${i + 1}`;
    objects += `<object id="${i + 1}" name="${safe}" type="model"><mesh><vertices>${vx}</vertices><triangles>${tx}</triangles></mesh></object>`;
    items += `<item objectid="${i + 1}" transform="${p.m.map(num).join(' ')}"/>`;
  });
  const model =
    '<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" ' +
    'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">' +
    `<resources>${objects}</resources><build>${items}</build></model>`;
  return zipSync({
    '[Content_Types].xml': strToU8(
      '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
        '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>',
    ),
    '_rels/.rels': strToU8(
      '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>',
    ),
    '3D/3dmodel.model': strToU8(model),
  });
}
