// Slicing on this device without fetching the model again (backend/app/engine/device.py, job_zip_lean):
// first the lean package (big mesh pieces only by SHA-256, the device has them cached), and only if the device
// lacks a piece (device_cache_miss) or is an older app that doesn't know lean packages (device_zip_invalid),
// the full package as before.
const FALLBACK = new Set(['device_cache_miss', 'device_zip_invalid']);

/** fetchJob(lean) → Response, run(Response) → {blob} | {code, detail}. Returns the result, or null if the
 *  server no longer has the job waiting. `stats` (optional) gets the bytes fetched per kind. */
export async function sliceWithReuse(fetchJob, run, stats = null) {
  let job = await fetchJob(true);
  if (!job.ok) return null;
  const lean = await job.blob();
  if (stats) stats.lean = lean.size;
  let r = await run(lean);
  if (r.blob || !FALLBACK.has(r.code)) return r;
  job = await fetchJob(false);
  if (!job.ok) return null;
  const full = await job.blob();
  if (stats) stats.full = full.size;
  return run(full);
}
