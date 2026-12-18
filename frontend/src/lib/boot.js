// Splash from index.html: it covers the app until the session is known and the first page (or the error
// with "Retry") is on screen, so nothing else shows in between. Then it fades out and is removed.
let done = false;

export function bootDone() {
  if (done) return;
  done = true;
  const el = document.getElementById('boot');
  if (!el) return;
  // after the next frame: the page has been painted under the splash
  requestAnimationFrame(() => {
    el.classList.add('done');
    setTimeout(() => el.remove(), 200);
  });
}
