// Texts per area: locales/<lang>/<area>.js (or <topic>/<area>.js, e.g. calib/retraction.js) export a part of
// the dictionary ({ area: { key: 'text' } }); de.js / en.js only collect them. A new feature adds its own file,
// named after what it is about (never numbered), in both languages with the same keys, so parallel branches
// don't collide. A part may add keys to an existing area, never overwrite one.

function isObj(v) {
  return v && typeof v === 'object' && !Array.isArray(v);
}

function mergeInto(target, part, where) {
  for (const [k, v] of Object.entries(part)) {
    const path = where ? `${where}.${k}` : k;
    if (isObj(v) && (target[k] === undefined || isObj(target[k]))) {
      target[k] = mergeInto(target[k] ? { ...target[k] } : {}, v, path);
    } else if (target[k] !== undefined) {
      throw new Error(`locale key defined twice: ${path}`);
    } else {
      target[k] = v;
    }
  }
  return target;
}

/** base: dictionary to start from ({} in de.js / en.js); parts: { 'file name': dictionary part } (as from import.meta.glob). */
export function mergeAreas(base, parts) {
  let out = { ...base };
  for (const name of Object.keys(parts).sort()) {
    try {
      out = mergeInto(out, parts[name], '');
    } catch (e) {
      throw new Error(`${name}: ${e.message}`);
    }
  }
  return out;
}
