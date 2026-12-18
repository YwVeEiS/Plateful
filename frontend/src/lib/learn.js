// Learning path (B5): helpers for the card on the printer page and More → First steps (backend: learn.py).
// Calibration steps ("calib_<kind>") take their name and text from the calib locale (calib.kind / calib.explain),
// so a new test in the backend's CALIB_STEPS needs no text here.
import { formatValue } from './calib.js';

export const GROUPS = ['start', 'calibrate', 'practice'];

/** Locale key of a step's name. */
export function titleKey(step) {
  return step.kind ? `calib.kind.${step.kind}` : `learn.step.${step.id}`;
}

/** Locale key of a step's short explanation. */
export function textKey(step) {
  return step.kind ? `calib.explain.${step.kind}` : `learn.text.${step.id}`;
}

/** Locale key of the button of an open step. */
export function actionKey(step) {
  return step.kind ? 'learn.action.calibrate' : `learn.action.${step.id}`;
}

/** The steps per group, in the order of GROUPS (empty groups left out). */
export function grouped(steps) {
  return GROUPS.map((g) => ({ id: g, steps: (steps ?? []).filter((s) => s.group === g) })).filter(
    (g) => g.steps.length,
  );
}

/** The value(s) a calibration step put into the profile, readable: "0.96", "0.6 mm"; empty without result. */
export function resultValue(step) {
  const v = step?.result?.values ?? {};
  return Object.entries(v)
    .filter(([k]) => k !== 'enable_pressure_advance' && k !== 'nozzle_temperature_initial_layer')
    .map(([k, x]) => formatValue(k, x))
    .join(' · ');
}

/** Slot name as on the printer: "T1", "Ext" (external spool), or the printer's own label. */
export function slotName(label, external = 'Ext') {
  const l = String(label ?? '');
  if (l === 'ext') return external;
  return /^\d+$/.test(l) ? `T${l}` : l;
}

/** Loaded slots without any applied calibration for the material in them. */
export function uncalibrated(slots) {
  return (slots ?? []).filter((s) => !s.done?.length);
}

/** The step the card suggests (the backend's "next"), or null when everything is done or skipped. */
export function nextStep(data) {
  if (!data?.next) return null;
  return data.steps.find((s) => s.id === data.next) ?? null;
}

/** Whether the card shows on the printer page: not hidden by the account and something left to do. */
export function cardVisible(data) {
  return !!data && !data.hidden && (!!data.next || uncalibrated(data.slots).length > 0);
}

/** Hash link of a step's button; calibration with the slot handed over when one is known. */
export function actionHref(step, slot) {
  if (!step?.action) return null;
  if (step.kind && slot) return `#${step.action}?printer=${slot.printer_id}&tool=${slot.tool}`;
  return `#${step.action}`;
}

/** Link to calibrate one slot. */
export function slotHref(slot) {
  return `#/more/calibrate?printer=${slot.printer_id}&tool=${slot.tool}`;
}
