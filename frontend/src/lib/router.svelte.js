// Minimaler Hash-Router: #/pfad/teil?x=1
// Hash statt echter Pfade: läuft so ohne Server-Regeln auch in der Tauri-App und hinter jedem Proxy.
function parse() {
  const hash = location.hash.replace(/^#/, '') || '/';
  const [path, qs = ''] = hash.split('?');
  const parts = path.split('/').filter(Boolean).map(decodeURIComponent);
  return { path, parts, query: Object.fromEntries(new URLSearchParams(qs)) };
}

export const route = $state(parse());

// Wie viele Schritte innerhalb der App navigiert wurde: „Zurück“ verlässt die App nie
let depth = 0;

window.addEventListener('hashchange', () => {
  Object.assign(route, parse());
});

export function go(path, { replace = false } = {}) {
  const target = path.startsWith('#') ? path : `#${path}`;
  if (replace) {
    history.replaceState(null, '', target);
    Object.assign(route, parse());
  } else {
    depth += 1;
    location.hash = target;
  }
}

/** Zurück in der App-Historie, sonst zum angegebenen Ziel. */
export function back(fallback = '/') {
  if (depth > 0) {
    depth -= 1;
    history.back();
  } else {
    go(fallback, { replace: true });
  }
}
