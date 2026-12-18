// Reduces the three.js font for text parts (Droid Sans Bold, Apache 2.0) to the characters a label needs.
// Run after a three.js update: npm run font:subset
// In:  node_modules/three/examples/fonts/droid/droid_sans_bold.typeface.json (all 591 glyphs, ~330 kB)
// Out: src/lib/fonts/droid_sans_bold.latin.typeface.json
// Kept: Basic Latin, Latin-1 (umlauts, ß, °, ±, ×, …), Latin Extended-A/B, common punctuation, € and a few
// technical signs. Dropped: Greek, Cyrillic and the rest. x_min/x_max are dropped too: the FontLoader only reads
// ha (advance) and o (outline). U+FFFD (�) stays: parts.js draws it for characters the font does not have.
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const src = resolve(root, 'node_modules/three/examples/fonts/droid/droid_sans_bold.typeface.json');
const out = resolve(root, 'src/lib/fonts/droid_sans_bold.latin.typeface.json');

const RANGES = [
  [0x0020, 0x007e], // Basic Latin: letters, digits, ASCII punctuation
  [0x00a0, 0x00ff], // Latin-1: umlauts, ß, °, ±, ×, ², µ, «», …
  [0x0100, 0x024f], // Latin Extended-A and -B (as far as the font has them)
  [0x2000, 0x200b], // spaces (thin, narrow, …)
  [0x2010, 0x2027], // dashes, quotes, bullet, ellipsis
  [0x2030, 0x203a], // ‰, primes, ‹ ›
  [0x20ac, 0x20ac], // €
  [0x2122, 0x2122], // ™
  [0x2212, 0x2212], // − (minus)
  [0x2248, 0x2248], // ≈
  [0x2260, 0x2260], // ≠
  [0x2264, 0x2265], // ≤ ≥
  [0x221e, 0x221e], // ∞
  [0xfffd, 0xfffd], // � placeholder for missing characters
];
const keep = (c) => RANGES.some(([a, b]) => c >= a && c <= b);

const font = JSON.parse(readFileSync(src, 'utf8'));
const glyphs = {};
for (const [ch, g] of Object.entries(font.glyphs)) {
  if (keep(ch.codePointAt(0))) glyphs[ch] = { ha: g.ha, o: g.o };
}
const subset = { ...font, glyphs };

mkdirSync(dirname(out), { recursive: true });
writeFileSync(out, JSON.stringify(subset) + '\n');
console.log(
  `${Object.keys(font.glyphs).length} → ${Object.keys(glyphs).length} glyphs, ${readFileSync(src).length} → ${readFileSync(out).length} bytes`,
);
