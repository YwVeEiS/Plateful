// Orca-Unterteilungsbaum je Dreieck (TriangleSelector in OrcaSlicer, Bambu Studio und PrusaSlicer).
// Ein Knoten ist entweder ein Blatt (Zahl = Zustand) oder {c, k}: c = geteilte Seiten | Sonderseite << 2,
// k = Kinder in Baum-Reihenfolge. Knoten werden nie verändert, nur neu gebaut (für Rückgängig).
// Gespeichert als Hex-Text aus 4-Bit-Werten in umgekehrter Reihenfolge, Kinder rückwärts.
// Teilungsregeln wie Farbwerk (src/lib/mesh/splitMesh.ts), dort mit den Slicern geprüft.

export const TREE = 254; // Byte-Wert für „dieses Dreieck hat einen Baum“
const MAX_DEPTH = 24;

export function isLeaf(node) {
  return typeof node === 'number';
}

// Hex-Text → Knoten; wirft bei kaputten Daten
export function decodeTree(hex) {
  if (!hex) return 0;
  const nib = [];
  for (let i = hex.length - 1; i >= 0; i--) {
    const v = parseInt(hex[i], 16);
    if (Number.isNaN(v)) throw new Error('paint');
    nib.push(v);
  }
  let pos = 0;
  const next = () => {
    if (pos >= nib.length) throw new Error('paint');
    return nib[pos++];
  };
  const visit = (depth) => {
    if (depth > MAX_DEPTH) throw new Error('paint');
    const n = next();
    const sides = n & 3;
    if (!sides) {
      let st = n >> 2;
      if (st === 3) {
        const x = next();
        st = x === 15 ? next() + 18 : x + 3;
      }
      return st;
    }
    if (sides !== 3 && n >> 2 === 3) throw new Error('paint');
    const kids = new Array(sides + 1);
    for (let i = sides; i >= 0; i--) kids[i] = visit(depth + 1);
    return { c: sides === 3 ? 3 : n, k: kids };
  };
  const node = visit(0);
  if (pos !== nib.length) throw new Error('paint');
  return node;
}

// Knoten → Hex-Text ('' = ungemalt)
export function encodeTree(node) {
  if (node === 0) return '';
  const nib = [];
  const visit = (n) => {
    if (isLeaf(n)) {
      if (n < 3) nib.push(n << 2);
      else if (n <= 17) nib.push(12, n - 3);
      else nib.push(12, 15, n - 18);
      return;
    }
    nib.push(n.c);
    for (let i = n.k.length - 1; i >= 0; i--) visit(n.k[i]);
  };
  visit(node);
  let s = '';
  for (let i = nib.length - 1; i >= 0; i--) s += nib[i].toString(16).toUpperCase();
  return s;
}

const mid = (p, q) => [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2];

// Ecken der Kinder in Baum-Reihenfolge (wie TriangleSelector::perform_split)
export function splitVerts(c, a, b, d) {
  const sides = c & 3;
  const s = sides === 3 ? 0 : c >> 2;
  const v = [a, b, d];
  const v0 = v[s];
  const v1 = v[(s + 1) % 3];
  const v2 = v[(s + 2) % 3];
  if (sides === 1) {
    const m12 = mid(v1, v2);
    return [
      [v0, v1, m12],
      [m12, v2, v0],
    ];
  }
  if (sides === 2) {
    const m01 = mid(v0, v1);
    const m20 = mid(v2, v0);
    return [
      [v0, m01, m20],
      [m01, v1, m20],
      [v1, v2, m20],
    ];
  }
  const m01 = mid(v0, v1);
  const m12 = mid(v1, v2);
  const m20 = mid(v2, v0);
  return [
    [v0, m01, m20],
    [m01, v1, m12],
    [m12, v2, m20],
    [m01, m12, m20],
  ];
}

// Teilbaum mit lauter gleichen Blättern → ein Blatt
export function collapse(node) {
  if (isLeaf(node)) return node;
  const k = node.k.map(collapse);
  if (k.every((x) => isLeaf(x) && x === k[0])) return k[0];
  return { c: node.c, k };
}

export function forLeaves(node, a, b, d, fn) {
  if (isLeaf(node)) {
    fn(node, a, b, d);
    return;
  }
  const kv = splitVerts(node.c, a, b, d);
  for (let i = 0; i < node.k.length; i++) forLeaves(node.k[i], kv[i][0], kv[i][1], kv[i][2], fn);
}

export function leafCount(node) {
  if (isLeaf(node)) return 1;
  let n = 0;
  for (const k of node.k) n += leafCount(k);
  return n;
}

// häufigster Zustand nach Fläche (Kinder einer Teilung gleich groß gerechnet, reicht für die Anzeige)
export function dominant(node) {
  if (isLeaf(node)) return node;
  const w = new Map();
  const walk = (n, f) => {
    if (isLeaf(n)) {
      w.set(n, (w.get(n) ?? 0) + f);
      return;
    }
    for (const k of n.k) walk(k, f / n.k.length);
  };
  walk(node, 1);
  let best = 0;
  let bw = -1;
  for (const [s, x] of w) if (x > bw) [best, bw] = [s, x];
  return best;
}

export function mapStates(node, fn) {
  if (isLeaf(node)) return fn(node);
  return collapse({ c: node.c, k: node.k.map((k) => mapStates(k, fn)) });
}

export function maxState(node) {
  if (isLeaf(node)) return node;
  return Math.max(...node.k.map(maxState));
}
