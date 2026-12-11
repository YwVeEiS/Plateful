// Step-by-step hint for sites that only download in the browser (Thingiverse): open the page, download the file,
// hand it to Plateful. The last step depends on where Plateful runs: the Android app takes files via "Share",
// everywhere else the file is dropped on or chosen in the print page.

/** Platform of the Plateful app from the address of its start page (nativeapp.js), null in a normal browser. */
export function platformOf(origin) {
  if (!origin) return null;
  if (/^https:\/\/appassets\.androidplatform\.net$/.test(origin)) return 'android';
  if (/^(tauri:\/\/localhost|https?:\/\/tauri\.localhost)$/.test(origin)) return 'desktop';
  if (origin === 'plateful://app') return 'ios';
  return null;
}

/** Locale keys (area link) of the steps for Thingiverse, in order, and the note below them. */
export function thingiverseSteps(platform) {
  const share = platform === 'android';
  return {
    steps: ['tv_step_open', 'tv_step_download', share ? 'tv_step_share' : 'tv_step_drop'],
    note: share ? 'tv_note_share' : 'tv_note_drop',
  };
}
