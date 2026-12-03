// Minimaler Hash-Router: #/pfad/teil?x=1
// Hash instead of real paths: that way it runs without server rules, also in the Tauri app and behind any proxy.
function parse() {
  const hash = location.hash.replace(/^#/, '') || '/';
  const [path, qs = ''] = hash.split('?');
  const parts = path.split('/').filter(Boolean).map(decodeURIComponent);
  return { path, parts, query: Object.fromEntries(new URLSearchParams(qs)) };
}

export const route = $state(parse());

// how many steps were navigated inside the app: "Back" never leaves the app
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

/** Back in the app history, otherwise to the given target. */
export function back(fallback = '/') {
  if (depth > 0) {
    depth -= 1;
    history.back();
  } else {
    go(fallback, { replace: true });
  }
}
