// Step-by-step hint for sites that only download in the browser (Thingiverse, Snapmaker Space, MakerOnline): open the
// page, download the file, hand it to Plateful. The last step depends on where Plateful runs: the Android app takes files via "Share",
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
  return browserSteps('thingiverse', platform);
}

/**
 * Steps for a site that only downloads in the browser (source as from /import/resolve), null for other sites.
 * Snapmaker's button "Open in Snapmaker Orca" opens the Mac app directly. On Android the site only offers
 * the button in the browser's desktop view (it checks the user agent), so there it is only the note.
 */
export function browserSteps(source, platform) {
  const share = platform === 'android';
  const hand = share ? 'tv_step_share' : 'tv_step_drop';
  const note = share ? 'tv_note_share' : 'tv_note_drop';
  if (source === 'thingiverse') return { steps: ['tv_step_open', 'tv_step_download', hand], note };
  if (source === 'makeronline') return { steps: ['mo_step_open', 'mo_step_download', hand], note };
  if (source === 'snapmaker') {
    if (platform === 'desktop')
      return { steps: ['sm_step_open', 'sm_step_signin', 'sm_step_orca'], note: 'sm_note_drop' };
    return {
      steps: ['sm_step_open', 'sm_step_signin', 'sm_step_download', hand],
      note: share ? 'sm_note_share' : note,
    };
  }
  return null;
}
