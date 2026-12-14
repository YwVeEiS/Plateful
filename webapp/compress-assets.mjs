// Pre-compress the built web app for nginx (gzip_static in webapp/default.conf):
// puts a .gz (gzip level 9) next to every text file in dist/assets, so nginx sends it
// as is instead of compressing on every request. Files that do not get smaller get no .gz.
// Run after the frontend build (webapp/Dockerfile, deploy scripts):
//
//   node webapp/compress-assets.mjs [frontend/dist/assets]
import { readdirSync, readFileSync, statSync, utimesSync, writeFileSync, rmSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { gzipSync, constants } from 'node:zlib';

const dir = process.argv[2] ?? join(dirname(fileURLToPath(import.meta.url)), '../frontend/dist/assets');
const TEXT = /\.(js|mjs|css|svg|json|wasm|html|txt|map)$/;

let count = 0;
let before = 0;
let after = 0;
for (const name of readdirSync(dir)) {
  const file = join(dir, name);
  if (!TEXT.test(name) || !statSync(file).isFile()) continue;
  const raw = readFileSync(file);
  const gz = gzipSync(raw, { level: constants.Z_BEST_COMPRESSION });
  if (gz.length >= raw.length) {
    rmSync(`${file}.gz`, { force: true });
    continue;
  }
  writeFileSync(`${file}.gz`, gz);
  // same time stamp as the original, so Last-Modified/ETag match
  const { atime, mtime } = statSync(file);
  utimesSync(`${file}.gz`, atime, mtime);
  count += 1;
  before += raw.length;
  after += gz.length;
}
console.log(`compress-assets: ${count} files, ${Math.round(before / 1024)} kB -> ${Math.round(after / 1024)} kB (${dir})`);
