// Long file and model names (components/Name.svelte).

/** Pieces of a name, each ending after a separator (_ - . / space): the browser may break a line
 *  between them, so a long name without spaces wraps at its parts instead of in the middle of a word. */
export function nameParts(name) {
  return String(name ?? '')
    .match(/[^_\-./\s]*(?:[_\-./\s]+|$)/g)
    .filter(Boolean);
}

// file endings worth keeping visible (also double ones like .gcode.3mf)
const EXT = /(\.[a-z0-9]{1,5}){1,2}$/i;

/** Splits a name for cutting in the middle: [head, tail]. The tail stays visible (the ending and the
 *  last few characters before it, where the version usually is), only the head is cut with …. */
export function splitTail(name, keep = 8) {
  const s = String(name ?? '');
  const ext = EXT.exec(s)?.[0] ?? '';
  const n = Math.min(s.length, ext.length + keep);
  if (s.length - n < 6) return [s, '']; // too short to be worth it: cut at the end
  // start the tail at a part of the name ("…_Dateiname", not "…ateiname") if one begins a little earlier
  let at = s.length - n;
  for (let i = at; i > Math.max(6, at - 4); i--) {
    if (/[_\-.\s]/.test(s[i - 1])) {
      at = i;
      break;
    }
  }
  return [s.slice(0, at), s.slice(at)];
}

/** A name inside a sentence (toasts): cut in the middle to at most `limit` characters, so the rest of the
 *  sentence stays readable. Same as short_name in backend/app/push.py (notifications). */
export function shortName(name, limit = 48) {
  const s = String(name ?? '');
  if (s.length <= limit) return s;
  const tail = Math.floor((limit - 1) / 3);
  return `${s.slice(0, limit - 1 - tail).trimEnd()}…${s.slice(-tail).trimStart()}`;
}
