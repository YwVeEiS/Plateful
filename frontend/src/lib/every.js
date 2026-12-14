// Polling that rests while the page is hidden (background tab, Android app in the background): runs fn right away
// and then every ms; while document.visibilityState is 'hidden' no timer runs, and on coming back fn runs at once.
// Returns a stop function (fits $effect: `$effect(() => every(load, 10000))`).
export function every(fn, ms, { immediate = true, doc = globalThis.document } = {}) {
  let id = null;
  const hidden = () => doc?.visibilityState === 'hidden';
  const run = () => {
    try {
      const r = fn();
      r?.catch?.(() => {});
    } catch {
      /* the next tick tries again */
    }
  };
  const start = () => {
    if (id === null) id = setInterval(run, ms);
  };
  const pause = () => {
    clearInterval(id);
    id = null;
  };
  const onVisibility = () => {
    if (hidden()) pause();
    else if (id === null) {
      run();
      start();
    }
  };
  if (!hidden()) {
    if (immediate) run();
    start();
  }
  doc?.addEventListener?.('visibilitychange', onVisibility);
  return () => {
    pause();
    doc?.removeEventListener?.('visibilitychange', onVisibility);
  };
}
