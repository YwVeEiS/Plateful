// Pages loaded on demand: lazy(() => import('./Page.svelte')) in pages/routes.js. The chunk is fetched once;
// `component` is reactive, so App.svelte shows the splash until it is there.
// After a deploy the old chunks are gone: a failed import reloads the page once (index.html is not cached,
// so the reload brings the new file names). A second failure within a minute shows an error instead of a loop.

const loaded = $state({}); // id → component
let nextId = 0;

const RELOAD_KEY = 'plateful-chunk-reload';

/** Reload once after a failed chunk; false if that already happened shortly before. */
export function reloadOnce(err) {
  let last = 0;
  try {
    last = Number(sessionStorage.getItem(RELOAD_KEY)) || 0;
  } catch {
    // no storage: reload anyway, the guard below falls back to the error
  }
  if (Date.now() - last < 60_000) {
    console.error('chunk failed to load after reload', err);
    return false;
  }
  try {
    sessionStorage.setItem(RELOAD_KEY, String(Date.now()));
  } catch {
    return false; // without the marker a reload could loop
  }
  location.reload();
  return true;
}

/** A page loaded on first use. → { component (undefined until loaded), load(): Promise<component> } */
export function lazy(loader) {
  const id = nextId++;
  let pending = null;
  return {
    get component() {
      return loaded[id];
    },
    load() {
      if (loaded[id]) return Promise.resolve(loaded[id]);
      return (pending ??= loader().then(
        (m) => (loaded[id] = m.default),
        (e) => {
          pending = null;
          throw e;
        },
      ));
    },
  };
}

/** Warm a page in an idle moment (preload, no error shown). */
export function warm(page) {
  if (!page || page.component) return;
  const run = () => page.load().catch(() => {});
  if ('requestIdleCallback' in window) requestIdleCallback(run, { timeout: 3000 });
  else setTimeout(run, 200);
}

// Vite's own preload of a chunk's CSS/dependencies failed (old deploy): reload as well
window.addEventListener('vite:preloadError', (e) => {
  if (reloadOnce(e.payload)) e.preventDefault();
});
