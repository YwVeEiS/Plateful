// For the tests (Node has no import.meta.glob): the area files of a language as de.js / en.js collect them.
import { readdirSync } from 'node:fs';
import { mergeAreas } from './merge.js';

/** Paths of the area files below locales/<lang>/, relative to it and sorted ('calib/fit.js'). */
export function areaFiles(lang) {
  return readdirSync(new URL(`./${lang}/`, import.meta.url), { recursive: true })
    .filter((f) => f.endsWith('.js'))
    .map((f) => f.split('\\').join('/'))
    .sort();
}

/** { './<lang>/<file>': dictionary part }, keyed like import.meta.glob in de.js / en.js. */
export async function areaParts(lang) {
  const out = {};
  for (const f of areaFiles(lang)) out[`./${lang}/${f}`] = (await import(`./${lang}/${f}`)).default;
  return out;
}

/** The whole dictionary of a language. */
export async function dictionary(lang) {
  return mergeAreas({}, await areaParts(lang));
}
