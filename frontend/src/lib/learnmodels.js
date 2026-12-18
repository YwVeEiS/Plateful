// Learning models (B9): the test models the backend marks with `learn` form the group "For learning" in the
// test model picker, each with "what to watch for"; after the print the rating card says what to check.

/** Picker groups: { learn: [...], other: [...] }, each in catalogue order. */
export function sampleGroups(models) {
  const list = Array.isArray(models) ? models : [];
  return { learn: list.filter((m) => m?.learn), other: list.filter((m) => !m?.learn) };
}

export const watchKey = (id) => `learnmodels.watch.${id}`;
export const checkKey = (id) => `learnmodels.check.${id}`;
export const nextKey = (id) => `learnmodels.next.${id}`;

/** Link of "what next" after printing a learning model (e.g. the fit calibration), for the job's printer. */
export function nextHref(learn, job) {
  if (!learn?.next) return null;
  return job?.printer_id != null ? `#${learn.next}?printer=${job.printer_id}` : `#${learn.next}`;
}
