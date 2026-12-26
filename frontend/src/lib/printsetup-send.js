// Slicing, sending and queueing the print draft (lib/printsetup.svelte.js). "Print" slices and starts in one step
// (the server starts the job after slicing, printing.run_then); "Preview" slices first and shows the layers.
import { t, errorText } from './i18n.svelte.js';
import { get, post, ApiError } from './api.js';
import { uploadFile } from './upload.js';
import { go } from './router.svelte.js';
import { linkWish } from './wishes.svelte.js';
import { toast } from './ui.svelte.js';
import { store, upsertJob } from './printers.svelte.js';
import {
  startOptions,
  plateNeedsConfirm,
  baseFilament,
  basicToSave,
  sliceEnded,
  sliceErrorCode,
} from './printsetup.js';

async function packPaint(d) {
  if (!d.paint?.length) return null;
  const { packLayer, packTrees } = await import('./painter.js');
  return Promise.all(
    d.paint.map(async (p) => {
      const out = { key: p.key, n: p.n };
      for (const l of ['color', 'supports', 'seam']) {
        if (p[l]) out[l] = await packLayer(p[l]);
        if (p.trees?.[l]?.size) out[`${l}_tree`] = await packTrees(p.trees[l]);
      }
      return out;
    }),
  );
}

/** What slicing and queueing share: the model as shown, paint, parts, mixes. */
async function modelPayload(d, { thumbnail = true } = {}) {
  const paint = await packPaint(d);
  const parts = d.partsKey ? await d.viewer?.act('partsPayload') : null;
  const base = baseFilament(d.baseFil, d.validMixes.length);
  // further plates only when the model is unchanged
  const plain = !(d.edit || paint || parts || base);
  return {
    plain,
    body: {
      use_creator: d.usesCreator,
      basic: d.basic,
      advanced: d.advancedOn ? d.advanced : {},
      process_profile: d.processProfileId,
      filament_profiles: d.filProfileIds,
      thumbnail: thumbnail && d.snapshotWanted() ? d.viewer?.snapshot(300) : null,
      // painted but not moved: send the current placement too (Plateful then writes the 3MF itself)
      // STL/OBJ always as shown (otherwise Orca turns it on its own)
      edit: d.edit ?? (paint || parts || base || d.file.ext !== '.3mf' ? d.viewer?.currentEdit() : null),
      extra_edits: d.edit ? d.extraEdits : [],
      paint,
      parts,
      mixes: d.validMixes,
      base_filament: base,
    },
  };
}

export const sendOpts = (d) => startOptions(d.caps, d.options);

/** Adaptive layer height as slicing would write it: the slice request, nothing stored (components/AdaptivePanel.svelte). */
export async function adaptivePreview(d) {
  const { body } = await modelPayload(d, { thumbnail: false });
  return post('/slices/adaptive', {
    file_id: d.fileId,
    printer_id: d.printerId,
    plate: d.plate,
    ...body,
    process_name: d.processName,
    filament_names: d.filNames,
    plate_type: d.plateType,
    mapping: d.mapping,
  });
}

function sliceNow(d, then = null) {
  if (!d.canSlice || d.slicing) return;
  d.sentKey = d.wantKey;
  startSlice(d, then);
}

async function startSlice(d, then = null) {
  d.sliceErr = null;
  try {
    localStorage.setItem('plateful-basic', basicToSave(d.basic));
  } catch {
    /* egal */
  }
  try {
    const { plain, body } = await modelPayload(d);
    const s = await post('/slices', {
      file_id: d.fileId,
      printer_id: d.printerId,
      plate: d.plate,
      ...body,
      process_name: d.processName,
      filament_names: d.filNames,
      plate_type: d.plateType,
      mapping: d.mapping,
      swap: d.swap,
      extra_plates: plain ? d.morePlates : [],
      device: d.onDevice,
      then,
    });
    if (!store.slices[s.id] || store.slices[s.id].status === 'queued') store.slices[s.id] = s;
    for (const g of s.group ?? []) {
      if (!store.slices[g.id]) store.slices[g.id] = { id: g.id, status: 'queued', params: { plate: g.plate } };
    }
    d.group = s.group ?? [];
    d.sliceId = s.id;
    // in case the live message came before the answer
    if (s.status !== 'done') {
      setTimeout(() => refreshSlice(d, s.id), 1500);
      for (const g of d.group.slice(1)) setTimeout(() => refreshSlice(d, g.id, true), 2500);
    }
  } catch (e) {
    d.sliceErr = e;
  }
}

async function refreshSlice(d, id, extra = false) {
  if (extra ? !d.group.some((g) => g.id === id) : id !== d.sliceId) return;
  // with "Print" in one step: keep looking until the server has started it (in case the live channel is gone)
  const open = (x) => x && (!sliceEnded(x.status) || (x.status === 'done' && x.params?.then?.state === 'waiting'));
  if (store.slices[id] && !open(store.slices[id])) return;
  try {
    store.slices[id] = await get(`/slices/${id}`);
  } catch {
    /* egal */
  }
  if (open(store.slices[id])) setTimeout(() => refreshSlice(d, id, extra), 4000);
}

/** Print, queue or only upload: already sliced → send; otherwise slice, the server starts the job afterwards. */
export function act(d, action, plateConfirmed = false) {
  d.actionsOpen = false;
  if (d.ready) return send(d, action, plateConfirmed);
  if (!d.canSlice || d.slicing) return;
  if (plateNeedsConfirm(d.printer, action, plateConfirmed)) {
    d.plateAsk = action;
    return;
  }
  d.plateAsk = null;
  d.afterSlice = null;
  sliceNow(d, { action, options: sendOpts(d), plate_confirmed: plateConfirmed });
}

export function preview(d) {
  if (d.result && !d.stale) {
    d.view = 'layers';
    return;
  }
  if (!d.canSlice || d.slicing) return;
  d.afterSlice = 'preview';
  sliceNow(d);
}

export async function send(d, action, plateConfirmed = false, shortOk = false) {
  if (!d.result) return;
  if (plateNeedsConfirm(d.printer, action, plateConfirmed)) {
    d.plateAsk = action;
    return;
  }
  d.plateAsk = null;
  if (action !== 'upload' && d.short.length && !shortOk) {
    d.shortAsk = { action, plateConfirmed };
    return;
  }
  d.shortAsk = null;
  d.sending = action;
  try {
    const opts = sendOpts(d);
    const job = await post('/jobs', { slice_id: d.sliceId, action, plate_confirmed: plateConfirmed, options: opts });
    upsertJob(job);
    await linkWish(d.wishId, job.id);
    // further plates: one after another through the queue
    const rest = d.groupDone ? d.group.slice(1) : []; // with many copies the same slice can appear more than once
    for (const g of rest) {
      upsertJob(
        await post('/jobs', { slice_id: g.id, action: action === 'upload' ? 'upload' : 'queue', options: opts }),
      );
    }
    const key = { print: 'print.started', queue: 'print.queued', upload: 'print.uploaded' }[action];
    toast(
      rest.length
        ? t('print.plates_sent', { n: rest.length + 1, name: d.printer.name })
        : t(key, { name: d.printer.name }),
    );
    go('/');
  } catch (e) {
    if (e.code === 'plate_not_clear') d.plateAsk = action;
    else toast(errorText(e), { kind: 'error', ms: 4500 });
  } finally {
    d.sending = '';
  }
}

/** "Next free printer": the order goes to the queue across printers (PoolTarget: wished colours, colour mode). */
export async function enqueue(d) {
  if (!d.canSlice || d.enqueuing) return;
  d.enqueuing = true;
  try {
    const { plain, body } = await modelPayload(d);
    const b = d.viewer?.act('bounds');
    const r = await post('/orders', {
      file_id: d.fileId,
      plate: d.plate,
      plates: plain ? d.morePlates : [],
      ...body,
      options: sendOpts(d),
      bounds: b && !b.isEmpty?.() ? [b.min.x, b.min.y, b.max.x, b.max.y, b.max.z - b.min.z] : null,
      bed: [d.bed, d.bed],
      wish_id: d.wishId,
      ...d.poolTarget.payload(),
    });
    const n = r.orders.length;
    toast(n > 1 ? t('pool.enqueued_n', { n }) : t('pool.enqueued'));
    go('/queue');
  } catch (e) {
    toast(errorText(e), { kind: 'error', ms: 4500 });
  } finally {
    d.enqueuing = false;
  }
}

export async function cancelChain(d) {
  if (!d.sliceId) return;
  try {
    store.slices[d.sliceId] = await post(`/slices/${d.sliceId}/cancel`, {});
    d.sentKey = '';
  } catch (e) {
    toast(errorText(e), { kind: 'error', ms: 4000 });
  }
}

export function sliceErrorText(d) {
  if (d.sliceErr) return errorText(d.sliceErr);
  if (d.slice?.status === 'failed') return errorText({ code: sliceErrorCode(d.slice) });
  return '';
}

export function heldText(code) {
  if (code === 'spool_short') return t('print.held_spool');
  if (code === 'nozzle_too_soft') return t('print.nozzle_too_soft');
  return errorText({ code });
}

/** Cut: split in the browser, put it into the library as a new 3MF, then go on with the new file. */
export async function doCut(d, { z, keep }) {
  if (d.cutting || !d.viewer) return;
  d.cutting = true;
  try {
    const r = await d.viewer.cut(z);
    if (!r || !r.rings) throw new ApiError(400, 'cut_nothing', null);
    const { flipX, layout, write3mf } = await import('./cut.js');
    const stem = (d.file?.name || 'Modell').replace(/\.(stl|3mf|obj)$/i, '');
    const parts = [];
    if (keep !== 'upper' && r.lower.length) parts.push({ name: t('cut.lower_name', { name: stem }), pos: r.lower });
    if (keep !== 'lower' && r.upper.length)
      parts.push({ name: t('cut.upper_name', { name: stem }), pos: flipX(r.upper) });
    const data = write3mf(layout(parts, d.bed));
    const f = await uploadFile(new File([data], `${stem} ${t('cut.suffix')}.3mf`, { type: 'model/3mf' }));
    toast(r.open ? t('cut.open_warn', { n: r.open }) : t('cut.done'), { ms: r.open ? 5000 : 2500 });
    d.editing = false;
    go(`/print/${f.id}`);
  } catch (e) {
    toast(errorText(e), { kind: 'error', ms: 4000 });
  } finally {
    d.cutting = false;
  }
}
