// How long slicing took, for the preview (pages/PrintSetup.svelte): "Sliced in 4.2 s". The backend stores the
// time from the start of the slice job to the finished result with the result (`duration`, printing._run_slice);
// a plate taken from the same run without slicing again is `cached`. Older slices only know Orca's own time
// (`slice_seconds`).

/** Seconds as a short time: "4,2 s" (German) / "4.2 s", "42 s", "1 min 5 s", "1 h 2 min". */
export function sliceSeconds(sec, lang = 'de') {
  if (sec == null || !isFinite(sec) || sec < 0) return '';
  if (Math.round(sec * 10) < 100) {
    const s = (Math.round(sec * 10) / 10).toFixed(1);
    return `${lang === 'de' ? s.replace('.', ',') : s} s`;
  }
  const all = Math.round(sec);
  if (all < 60) return `${all} s`;
  const h = Math.floor(all / 3600);
  const m = Math.floor((all % 3600) / 60);
  const s = all % 60;
  if (h) return m ? `${h} h ${m} min` : `${h} h`;
  return s ? `${m} min ${s} s` : `${m} min`;
}

/** Locale key and placeholders of the line for a slice result, or null (nothing known).
 *  onDevice: sliced on this device (Mac app, Android). */
export function sliceTimeText(result, onDevice = false, lang = 'de') {
  if (!result) return null;
  if (result.cached) return { key: 'slicetime.cached', vars: {} };
  const sec = result.duration ?? (result.slice_seconds > 0 ? result.slice_seconds : null);
  const time = sliceSeconds(sec, lang);
  if (!time) return onDevice ? { key: 'print.sliced_device', vars: {} } : null;
  return { key: onDevice ? 'slicetime.device' : 'slicetime.server', vars: { time } };
}
