// QIDI printers (Plus4, Q2, Max4) with the QIDI Box: experimental, read from Klipper's save_variables.

/** Is this a QIDI printer model (catalog id like "orca:Qidi X-Plus 4 0.4 nozzle")? */
export function isQidiModel(model) {
  return /qidi/i.test(String(model ?? ''));
}

/** Does the printer report a QIDI Box (state.changer from the Moonraker adapter)? */
export function hasQidiBox(state) {
  return state?.changer === 'qidi_box';
}
