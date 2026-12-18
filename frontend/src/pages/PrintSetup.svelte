<script>
  // Print flow for a file: preview, printer, colors, settings. "Print" slices and starts in one step
  // (the server starts the job after slicing, printing.run_then); "Preview" slices first and shows the layers.
  import { untrack } from 'svelte';
  import Page from '../components/Page.svelte';
  import Button from '../components/Button.svelte';
  import Icon from '../components/Icon.svelte';
  import Name from '../components/Name.svelte';
  import List from '../components/List.svelte';
  import Row from '../components/Row.svelte';
  import Segmented from '../components/Segmented.svelte';
  import Sheet from '../components/Sheet.svelte';
  import Switch from '../components/Switch.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import ModelView from '../components/ModelView.svelte';
  import LayerView from '../components/LayerView.svelte';
  import EditPanel from '../components/EditPanel.svelte';
  import PaintPanel from '../components/PaintPanel.svelte';
  import MixPanel from '../components/MixPanel.svelte';
  import AdvancedSettings from '../components/AdvancedSettings.svelte';
  import PurposeChips from '../components/PurposeChips.svelte';
  import HelpButton from '../components/HelpButton.svelte';
  import { t, i18n, errorText } from '../lib/i18n.svelte.js';
  import { get, post, ApiError } from '../lib/api.js';
  import { uploadFile } from '../lib/upload.js';
  import { go, route } from '../lib/router.svelte.js';
  import WishNote from '../components/WishNote.svelte';
  import { linkWish } from '../lib/wishes.svelte.js';
  import { toast } from '../lib/ui.svelte.js';
  import {
    store,
    startPrinters,
    printerById,
    modelLabel,
    samePrinter,
    autoMapping,
    usableTools,
    duration,
    grams,
    endClock,
    onColor,
    upsertJob,
  } from '../lib/printers.svelte.js';
  import SlotFilament from '../components/SlotFilament.svelte';
  import PoolTarget from '../components/PoolTarget.svelte';
  import NextHint from '../components/troubleshoot/NextHint.svelte';
  import { deviceSlicer } from '../lib/nativeapp.js';
  import { sliceOnDevice } from '../lib/device.js';
  import { sliceTimeText } from '../lib/slicetime.js';
  import { flowCaliDefault } from '../lib/calib.js';
  import PreCheck from '../components/PreCheck.svelte';
  import { precheck } from '../lib/precheck.js';
  import { fixedLanes, ownLanes } from '../lib/lanes.js';
  import { enclosed } from '../lib/materials.js';
  import { money, spoolStore, loadSpools } from '../lib/spools.svelte.js';

  let { fileId } = $props();

  startPrinters();

  const BED = { snapmaker_u1: 270, bambu_p1s: 256, bambu_x1c: 256 };

  let file = $state(null);
  let loadError = $state(null);
  let printerId = $state(null);
  let useCreator = $state(true);
  let plate = $state(1);
  let morePlates = $state([]); // further plates, sliced in the same run and printed one after another
  let group = $state([]); // [{id, plate}] of the last slice job
  let mapping = $state([]);
  let basic = $state(loadBasic());
  let advancedOn = $state(loadFlag('plateful-advanced-on'));
  let advanced = $state({}); // only changed Orca values, apply to this print
  let plateType = $state(null);
  let options = $state({ bed_level: true, flow_cali: false, timelapse: false });
  let moreOpen = $state(loadFlag('plateful-more-open')); // "More settings" unfolded
  let printerPick = $state(false);
  let actionsOpen = $state(false); // ⋯: queue, only upload
  let afterSlice = $state(null); // 'preview': show the layers when the slice is done

  let sliceId = $state(null);
  let sliceErr = $state(null);
  let viewer = $state();
  let viewerSettled = $state(false);
  let view = $state('model'); // model | layers
  let editing = $state(false); // editing in 3D
  let editFull = $state(''); // full EditPanel open (its start tab); '' = only the quick bar
  let edit = $state(null); // [{src, m}] or null (unchanged)
  let extraEdits = $state([]); // many copies: edit per further plate (only applies with edit)
  let editInfo = $state({});
  let editOutside = $state(false);
  let canEdit = $state(false);
  let painting = $state(false); // Malen (M5)
  let paint = $state.raw(null); // [{key, n, color?, supports?, seam?}] (Uint8Array per triangle, 255 = unchanged, 254 = tree in trees)
  let paintVersion = $state(0);
  let paintUndo = $state(false);
  let canPaint = $state(false);
  let reserve = null; // {n, tool}: colour that is added as a new filament on the first stroke
  let picking = $state(null); // index of the filament whose spool is being chosen
  // own profiles (More → Profiles): process instead of quality, filament per model filament (null = matching the spool)
  let ownProfiles = $state([]);
  let processProfile = $state(null);
  let filProfiles = $state([]);
  get('/profiles')
    .then((r) => (ownProfiles = r.profiles))
    .catch(() => null);
  const ownFilaments = $derived(ownProfiles.filter((x) => x.kind === 'filament'));
  const ownProcesses = $derived(ownProfiles.filter((x) => x.kind === 'process'));
  // Orca's own profiles for the chosen printer; a choice is stored as "sys:<name>", own profiles as their id
  let sysProfiles = $state({ processes: [], filaments: [] });
  let filSearch = $state('');
  const isSys = (v) => typeof v === 'string' && v.startsWith('sys:');
  const processProfileId = $derived(typeof processProfile === 'number' ? processProfile : null);
  const processName = $derived(isSys(processProfile) ? processProfile.slice(4) : null);
  let sending = $state('');
  let plateAsk = $state(null); // action run after "Plate is clear"
  let shortAsk = $state(null); // { action, plateConfirmed } run after "Print anyway"

  const analysis = $derived(file?.analysis ?? {});
  const baseFilaments = $derived(analysis.filaments?.length ? analysis.filaments : [{ color: null, type: null }]);
  // painted colours beyond the file's (M5)
  let extraFilaments = $state([]);
  let partsKey = $state(''); // parts and height ranges (lib/parts.js), '' = none
  let partsMax = 0; // highest filament number in parts
  // mixed colours (Color Mixing): [{a, b, ratio}], baseFil '' or 'm1' … = whole model in this mix
  let mixes = $state([]);
  let baseFil = $state('');
  const filaments = $derived([...baseFilaments, ...extraFilaments]);
  const filProfileIds = $derived(filaments.map((_, i) => (typeof filProfiles[i] === 'number' ? filProfiles[i] : null)));
  const filNames = $derived(filaments.map((_, i) => (isSys(filProfiles[i]) ? filProfiles[i].slice(4) : null)));
  $effect(() => {
    const id = printerId;
    sysProfiles = { processes: [], filaments: [] };
    if (!id) return;
    get(`/printers/${id}/system-profiles`)
      .then((r) => {
        if (printerId === id) sysProfiles = r;
      })
      .catch(() => {});
  });
  // filament profiles for the colour being picked: same material first, then by search
  const sysFilChoices = $derived.by(() => {
    if (picking == null) return [];
    const want = (toolFor(picking)?.type || filaments[picking]?.type || '').toUpperCase();
    const q = filSearch.trim().toLowerCase();
    let list = sysProfiles.filaments;
    if (q) list = list.filter((f) => `${f.name} ${f.type} ${f.vendor}`.toLowerCase().includes(q));
    else if (want) list = list.filter((f) => f.type === want);
    return list.slice(0, 60);
  });
  const plates = $derived(analysis.plates ?? []);
  const printer = $derived(printerId ? printerById(printerId) : null);
  const model = $derived(printer ? store.catalog?.models?.[printer.model] : null);
  // build plate of the chosen printer (mm); the 3D view is rebuilt on a change
  const bed = $derived(BED[printer?.model] ?? 256);
  const tools = $derived(usableTools(printer));
  // slots with a spool the printer doesn't recognise: set their filament by hand (SlotFilament)
  const unknownTools = $derived((printer?.state?.tools ?? []).filter((x) => !x.empty && !x.type && !x.color));
  let slotFor = $state(null);
  const isBambu = $derived(printer?.protocol === 'bambu');
  // bed levelling and timelapse switches exist for Bambu and the U1; other Klipper printers start plainly
  const hasOptions = $derived(isBambu || printer?.model === 'snapmaker_u1');
  // X1 (lidar): the printer can measure flow dynamics (pressure advance) itself at the start. Always off by
  // default; the hint says when every slot the print uses already has a pressure advance in its profile.
  // P1/A1 have no lidar: no switch, always off.
  const autoFlow = $derived(isBambu && !!model?.auto_flow);
  let paTools = $state(null); // {index: profile has a PA} of the chosen printer
  let paFor = 0;
  const usesPa = $derived(autoFlow && !!paTools && !flowCaliDefault(paTools, mapping));
  $effect(() => {
    const id = printerId;
    paTools = null;
    if (!id || !autoFlow) return;
    const my = ++paFor;
    get(`/calibrations/pressure-advance?printer_id=${id}`)
      .then((r) => my === paFor && (paTools = r.tools ?? {}))
      .catch(() => my === paFor && (paTools = {}));
  });
  const creatorPossible = $derived(file?.ext === '.3mf' && !!analysis.creator_settings);
  // in the app with "Slice on this device": the server prepares, Orca runs here (lib/device.js)
  const onDevice = !!deviceSlicer();
  $effect(() => {
    for (const s of [slice, ...groupSlices.map((g) => g.s)]) {
      if (s?.status === 'device') sliceOnDevice(s.id);
    }
  });
  // settings for another printer (e.g. a P2S project on the U1): take our own by default;
  // "From the file" then only takes the shape settings (backend: catalog.DESIGN_KEYS)
  const creatorForeign = $derived(
    creatorPossible && !!printer && !samePrinter(printer.model, analysis.creator_printer),
  );
  $effect(() => {
    const f = creatorForeign;
    if (creatorPossible) untrack(() => (useCreator = !f));
  });
  const slice = $derived(sliceId ? store.slices[sliceId] : null);
  const result = $derived(slice?.status === 'done' ? slice.result : null);
  const used = $derived(result?.used_filaments ?? null);
  // how long slicing took ("Sliced in 4.2 s", "From the cache")
  const sliceTime = $derived(sliceTimeText(result, !!slice?.params?.device, i18n.lang));

  // estimated filament cost (spool price from Spoolman, otherwise the default price) and spools running low
  let cost = $state(null);
  $effect(() => {
    const id = result ? sliceId : null;
    cost = null;
    if (!id) return;
    get(`/slices/${id}/cost`)
      .then((c) => {
        if (sliceId === id) cost = c;
      })
      .catch(() => {});
  });
  const short = $derived(cost?.short ?? []);
  // only a warning: the print still starts (printers pause on their own when a spool runs out)
  const shortText = (f) =>
    f.slot
      ? t('print.spool_short', { missing: grams(f.missing), slot: f.slot })
      : t('print.spool_short_any', { missing: grams(f.missing) });
  const groupSlices = $derived(group.length > 1 ? group.map((g) => ({ ...g, s: store.slices[g.id] })) : []);
  const groupDone = $derived(groupSlices.length > 0 && groupSlices.every((g) => g.s?.status === 'done'));
  // with several plates only send when all are done
  const ready = $derived(!!result && !stale && (group.length < 2 || groupDone));
  const groupTotal = $derived(
    groupDone
      ? {
          seconds: groupSlices.reduce((a, g) => a + (g.s.result.seconds || 0), 0),
          grams: groupSlices.reduce((a, g) => a + (g.s.result.grams_total || 0), 0),
        }
      : null,
  );
  const end = $derived(result ? endClock(result.seconds, i18n.lang) : null);
  const thumbUrl = $derived(
    analysis.plates?.find((p) => p.index === plate)?.thumbnail ? `/api/files/${fileId}/plates/${plate}.png` : '',
  );

  function loadFlag(key) {
    try {
      return localStorage.getItem(key) === '1';
    } catch {
      return false;
    }
  }

  function saveFlag(key, on) {
    try {
      localStorage.setItem(key, on ? '1' : '0');
    } catch {
      /* egal */
    }
  }

  function toggleAdvanced(on) {
    saveFlag('plateful-advanced-on', on);
  }

  function toggleMore() {
    moreOpen = !moreOpen;
    saveFlag('plateful-more-open', moreOpen);
  }

  // quality and strength are remembered; supports and brim come from the model (smart settings) or the user
  function loadBasic() {
    const b = { quality: 'standard', supports: 'off', adhesion: 'auto', strength: 'normal' };
    try {
      const saved = JSON.parse(localStorage.getItem('plateful-basic') || '{}');
      if (saved.quality) b.quality = saved.quality;
      if (saved.strength) b.strength = saved.strength;
      if (saved.finish === 'decor') b.finish = saved.finish;
    } catch {
      /* egal */
    }
    return b;
  }

  // smart settings (lib/detect.js): supports and brim from the shape of the model and the material,
  // unless they were picked by hand for this model
  let smart = $state(null);
  let manual = { supports: false, adhesion: false };
  const WARP = ['ABS', 'ASA', 'PC', 'PA', 'NYLON', 'PPS'];
  const warpType = $derived(
    shownIdx
      .map((i) => (toolFor(i)?.type || filaments[i]?.type || '').toUpperCase())
      .find((x) => WARP.some((w) => x.startsWith(w))) ?? null,
  );
  const smartAdhesion = $derived(smart ? (smart.adhesion === 'on' || warpType ? 'on' : 'auto') : null);
  const smartOff = $derived(creatorPossible && useCreator);
  // the printer's own overhang and bridge limits for the material of the first slot (calibration K3), else the
  // fixed ones of lib/detect.js
  let limits = $state(null);
  const limitsKey = $derived.by(() => {
    const m = tools.find((x) => x.index === mapping[0])?.type;
    return printerId && m ? JSON.stringify([printerId, m]) : '';
  });
  $effect(() => {
    const key = limitsKey;
    limits = null;
    if (!key) return;
    const [p, m] = JSON.parse(key);
    get(`/calibrations/limits?printer_id=${p}&material=${encodeURIComponent(m)}`)
      .then((r) => key === limitsKey && (limits = r.match ?? null))
      .catch(() => {});
  });
  let detectTimer = null;
  function runDetect() {
    clearTimeout(detectTimer);
    detectTimer = setTimeout(async () => {
      if (!viewer || editing || painting) return;
      try {
        smart = await viewer.detect(limits);
      } catch (e) {
        console.warn('detect', e);
        smart = null;
      }
    }, 250);
  }
  // after moving, rotating or arranging: look again
  $effect(() => {
    edit;
    extraEdits;
    limits;
    if (!editing && !painting && viewerSettled) untrack(runDetect);
  });
  $effect(() => {
    const s = smart;
    const a = smartAdhesion;
    if (!s || smartOff) return;
    untrack(() => {
      if (!manual.supports && basic.supports !== s.supports) basic.supports = s.supports;
      if (!manual.adhesion && basic.adhesion !== a) basic.adhesion = a;
    });
  });
  $effect(() => {
    viewer?.showOverhangs(!painting && !smartOff);
  });
  // STL/OBJ: lay each object on the face with the fewest overhangs that stands safely (only when clearly better),
  // sliced exactly as shown. 3MF only by the button (makers have mostly oriented it already).
  let oriented = $state(null); // {turned, overhang, before} after turning
  async function autoOrient() {
    if (file?.ext === '.3mf' || edit || fromSlice) return;
    try {
      const r = await viewer?.orientBest({ all: true, strict: true, limits });
      oriented = r?.turned ? r : null;
    } catch (e) {
      console.warn('orient', e);
    }
  }
  function undoOrient() {
    oriented = null;
    viewer?.act('reset');
  }

  function applySmart() {
    manual = { supports: false, adhesion: false };
    basic.supports = smart.supports;
    basic.adhesion = smartAdhesion;
  }
  const smartText = $derived.by(() => {
    if (!smart) return '';
    const sup = { off: 'smart.no_supports', auto: 'smart.supports_auto', everywhere: 'smart.supports_everywhere' }[
      smart.supports
    ];
    const out = [t(sup)];
    if (warpType) out.push(t('smart.brim_warp', { type: warpType }));
    else if (smart.adhesion === 'on') out.push(t('smart.brim_small'));
    if (limits)
      out.push(
        t('smart.limits', { a: `${Math.round(limits.overhang_angle)}°`, b: `${Math.round(limits.bridge_length)} mm` }),
      );
    return out.join(' ');
  });

  // load the file
  $effect(() => {
    get(`/files/${fileId}`)
      .then((f) => {
        file = f;
        plate = f.analysis?.plates?.[0]?.index ?? 1;
      })
      .catch((e) => (loadError = e));
  });

  // approved wish (family mode, #/print/<id>?wish=<wish>): the job created here is linked to the wish
  const wishId = Number(route.query.wish) || null;

  // "Next free printer" (queue across printers, #/print/<id>?pool=1): the preview stays on the chosen printer,
  // "Queue" hands the print to the next free printer that fits (PoolTarget: wished colours, colour mode)
  let pool = $state(route.query.pool === '1');
  let poolTarget = $state();
  let enqueuing = $state(false);
  async function enqueue() {
    if (!canSlice || enqueuing) return;
    enqueuing = true;
    try {
      const paintData = await packPaint();
      const partsData = partsKey ? await viewer?.act('partsPayload') : null;
      const base = baseFil && Number(baseFil.slice(1)) <= validMixes.length ? baseFil : null;
      const b = viewer?.act('bounds');
      const r = await post('/orders', {
        file_id: fileId,
        plate,
        plates: edit || paintData || partsData || base ? [] : morePlates,
        use_creator: creatorPossible && useCreator,
        basic,
        advanced: advancedOn ? advanced : {},
        process_profile: processProfileId,
        filament_profiles: filProfileIds,
        thumbnail: snapshotWanted() ? viewer?.snapshot(300) : null,
        edit: edit ?? (paintData || partsData || base || file.ext !== '.3mf' ? viewer?.currentEdit() : null),
        extra_edits: edit ? extraEdits : [],
        paint: paintData,
        parts: partsData,
        mixes: validMixes,
        base_filament: base,
        options: sendOpts(),
        bounds: b && !b.isEmpty?.() ? [b.min.x, b.min.y, b.max.x, b.max.y, b.max.z - b.min.z] : null,
        bed: [bed, bed],
        wish_id: wishId,
        ...poolTarget.payload(),
      });
      const n = r.orders.length;
      toast(n > 1 ? t('pool.enqueued_n', { n }) : t('pool.enqueued'));
      go('/queue');
    } catch (e) {
      toast(errorText(e), { kind: 'error', ms: 4500 });
    } finally {
      enqueuing = false;
    }
  }

  // "Print again" from the library (#/print/<id>?from=<slice>): take the settings of that slice
  const fromSlice = Number(route.query.from) || null;
  let prefill = $state(fromSlice ? 'pending' : null); // pending | ready | null
  let prefillParams = null;
  if (fromSlice) {
    get(`/slices/${fromSlice}`)
      .then((s) => (s.file_id === fileId ? (prefillParams = s) : null))
      .catch(() => null)
      .finally(() => (prefill = prefill === 'pending' ? 'ready' : prefill));
  }

  $effect(() => {
    if (prefill !== 'ready' || !file || !store.printers.length) return;
    prefill = null;
    const s = prefillParams;
    if (!s) return;
    const p = s.params || {};
    const pr = store.printers.find((x) => x.id === s.printer_id);
    if (pr) choosePrinter(pr.id);
    if (plates.some((x) => x.index === p.plate)) plate = p.plate;
    if (p.basic) {
      basic = { ...basic, ...p.basic };
      manual = { supports: true, adhesion: true };
    }
    if (p.profiles?.process?.id) processProfile = p.profiles.process.id;
    if (p.profiles?.filaments) {
      const fp = [];
      for (const [i, info] of Object.entries(p.profiles.filaments)) fp[Number(i)] = info.id;
      filProfiles = fp;
    }
    if (p.system_profiles?.process) processProfile = 'sys:' + p.system_profiles.process;
    if (p.system_profiles?.filaments) {
      const fp = [...filProfiles];
      for (const [i, name] of Object.entries(p.system_profiles.filaments)) fp[Number(i)] = 'sys:' + name;
      filProfiles = fp;
    }
    if (p.advanced && Object.keys(p.advanced).length) {
      advanced = { ...p.advanced };
      advancedOn = true;
    }
    if (p.plate_type && (!pr || store.catalog?.models?.[pr.model]?.plates?.includes(p.plate_type)))
      plateType = p.plate_type;
    if (typeof p.use_creator === 'boolean' && creatorPossible) useCreator = p.use_creator;
    if (pr && Array.isArray(p.mapping) && p.mapping.length >= baseFilaments.length) {
      const valid = new Set(usableTools(pr).map((x) => x.index));
      const m = p.mapping.slice(0, baseFilaments.length);
      // "Print again" with other slots (#/print/<id>?from=<slice>&slots=<filament>:<slot>,…)
      for (const pair of String(route.query.slots || '').split(',')) {
        const [i, slot] = pair.split(':').map(Number);
        if (Number.isInteger(i) && i >= 0 && i < m.length && valid.has(slot)) m[i] = slot;
      }
      if (m.every((x) => valid.has(x))) mapping = m;
    }
    toast(t(p.edit || p.painted ? 'library.again_lost' : 'library.again_hint'), { ms: 3500 });
  });

  // "Something went wrong" help: its suggestion for the next print of this model, can be undone
  let beforeNext = null;
  function takeNext(n) {
    beforeNext = { basic: { ...basic }, advanced: { ...advanced }, advancedOn, manual: { ...manual } };
    basic = { ...basic, ...n.basic };
    for (const k of Object.keys(n.basic || {})) if (k in manual) manual[k] = true;
    if (Object.keys(n.advanced || {}).length) {
      advanced = { ...advanced, ...n.advanced };
      advancedOn = true;
    }
  }
  function undoNext() {
    if (!beforeNext) return;
    ({ basic, advanced, advancedOn, manual } = beforeNext);
    beforeNext = null;
  }

  // preselect a printer: the last used one, otherwise a free one, otherwise the first
  $effect(() => {
    if (printerId || !store.printers.length || prefill) return;
    let last = null;
    try {
      last = Number(localStorage.getItem('plateful-printer'));
    } catch {
      /* egal */
    }
    const p =
      store.printers.find((x) => x.id === last && x.state?.status !== 'offline') ||
      store.printers.find((x) => x.state?.status === 'idle') ||
      store.printers.find((x) => x.state?.status !== 'offline') ||
      store.printers[0];
    choosePrinter(p.id);
  });

  function choosePrinter(id) {
    printerId = id;
    try {
      localStorage.setItem('plateful-printer', String(id));
    } catch {
      /* egal */
    }
    const p = printerById(id);
    plateType = p?.settings?.plate ?? store.catalog?.models?.[p?.model]?.default_plate ?? 'textured';
    options.bed_level = true;
    options.flow_cali = false;
    // Orca profiles belong to one printer
    if (isSys(processProfile)) processProfile = null;
    if (filProfiles.some(isSys)) filProfiles = filProfiles.map((v) => (isSys(v) ? null : v));
    remap();
  }

  function remap() {
    if (!file) return;
    mapping = autoMapping(filaments, printer, shownIdx.length > 1);
  }

  // tools change (spool swapped) or the file arrives: map again if the mapping no longer fits
  $effect(() => {
    if (!file || !printer) return;
    const valid = new Set(tools.map((x) => x.index));
    if (mapping.some((m) => tools.length && !valid.has(m))) remap();
    else if (mapping.length !== filaments.length) {
      // painted colours added/removed: keep the existing mapping
      if (mapping.length && mapping.length < filaments.length) {
        mapping = [...mapping, ...autoMapping(filaments, printer, shownIdx.length > 1).slice(mapping.length)];
      } else if (mapping.length > filaments.length && filaments.length) mapping = mapping.slice(0, filaments.length);
      else remap();
    }
  });

  // viewer: take an image first, then slice (for the preview image on the printer)
  function snapshotWanted() {
    return file && (file.ext !== '.3mf' || !thumbUrl || !!edit);
  }

  function togglePlate(idx) {
    if (idx === plate) {
      if (!morePlates.length) return;
      plate = morePlates[0];
      morePlates = morePlates.slice(1);
    } else if (morePlates.includes(idx)) {
      morePlates = morePlates.filter((x) => x !== idx);
    } else {
      morePlates = [...morePlates, idx].sort((a, b) => a - b);
      edit = null;
      extraEdits = [];
      paint = null;
      painting = false;
      extraFilaments = [];
    }
  }

  function showPlate(idx) {
    if (morePlates.includes(idx)) {
      // same choice, only viewing another plate: show the existing result, don't slice again
      morePlates = [...morePlates.filter((x) => x !== idx), plate].sort((a, b) => a - b);
      const g = group.find((x) => x.plate === idx);
      if (g) sliceId = g.id;
    }
    plate = idx;
  }

  // painting: filament number for a tool (add a new colour only on the first stroke)
  function colorOf(idx) {
    const i = mapping.indexOf(idx);
    if (i >= 0) return i + 1;
    const n = filaments.length + 1;
    if (n > 16) return null;
    reserve = { n, tool: idx };
    return n;
  }

  function onPaint(e) {
    paint = e.paint?.length ? e.paint : null;
    paintVersion = e.version;
    paintUndo = e.canUndo;
    if (reserve && e.colors >= reserve.n && filaments.length + 1 === reserve.n) {
      const tl = tools.find((x) => x.index === reserve.tool);
      extraFilaments = [...extraFilaments, { color: tl?.color ?? null, type: tl?.type ?? null }];
      mapping = [...mapping, reserve.tool];
      reserve = null;
    }
  }

  function stopPainting() {
    painting = false;
    // remove new colours that are no longer used at the end
    const used = viewer?.paintAct('usedColors') ?? 1;
    const keep = Math.max(0, Math.max(used, partsMax) - baseFilaments.length);
    if (extraFilaments.length > keep) {
      extraFilaments = extraFilaments.slice(0, keep);
      mapping = mapping.slice(0, baseFilaments.length + keep);
    }
    reserve = null;
  }

  async function packPaint() {
    if (!paint?.length) return null;
    const { packLayer, packTrees } = await import('../lib/painter.js');
    return Promise.all(
      paint.map(async (p) => {
        const out = { key: p.key, n: p.n };
        for (const l of ['color', 'supports', 'seam']) {
          if (p[l]) out[l] = await packLayer(p[l]);
          if (p.trees?.[l]?.size) out[`${l}_tree`] = await packTrees(p.trees[l]);
        }
        return out;
      }),
    );
  }

  // parts in further filaments: add filaments up to that number (the printer's tools in order)
  function growFor(n) {
    while (filaments.length < Math.min(n, 16)) {
      const tl = tools[filaments.length] ?? tools[tools.length - 1];
      extraFilaments = [...extraFilaments, { color: tl?.color ?? null, type: tl?.type ?? null }];
      mapping = [...mapping, tl?.index ?? 0];
    }
  }

  // highest filament number a mixed colour needs
  function mixNeed() {
    return Math.max(0, ...mixes.flatMap((m) => [m.a, m.b]));
  }
  // only send mixes of existing filaments
  const validMixes = $derived(mixes.filter((m) => m.a !== m.b && m.a <= filaments.length && m.b <= filaments.length));
  // colours the chosen plates really use. 3MF projects often list all filaments of the project or AMS,
  // even if the object is single-colour. Unknown (painted, no info) or painted here: show all.
  const shownIdx = $derived.by(() => {
    const all = filaments.map((_, i) => i);
    if (paint) return all;
    const set = new Set();
    for (const idx of [plate, ...morePlates]) {
      const pl = plates.find((x) => x.index === idx);
      if (!pl?.filaments) return all;
      for (const i of pl.filaments) set.add(i);
    }
    for (let i = baseFilaments.length; i < filaments.length; i++) set.add(i);
    if (partsKey) for (let i = 0; i < partsMax; i++) set.add(i);
    for (const m of mixes) {
      set.add(m.a - 1);
      set.add(m.b - 1);
    }
    const out = all.filter((i) => set.has(i));
    return out.length ? out : all;
  });
  // hidden filaments run with the first visible one (Orca needs a profile for each);
  // if one becomes visible (mixed colour, part), it gets a tool of its own, a free one if possible
  let prevShown = null;
  $effect(() => {
    const s = shownIdx;
    if (mapping.length !== filaments.length) return;
    let m = mapping;
    if (prevShown && s.length > prevShown.length) {
      const taken = new Set(prevShown.map((i) => m[i]));
      m = [...m];
      for (const i of s) {
        if (prevShown.includes(i)) continue;
        const free = usableTools(printer).filter((x) => !taken.has(x.index) && x.index !== 254);
        const pick = free.length ? autoMapping([filaments[i]], { state: { tools: free } }, true)[0] : m[i];
        m[i] = pick;
        taken.add(pick);
      }
    }
    prevShown = s;
    if (s.length < filaments.length) {
      const v = m[s[0]];
      if (m.some((x, i) => !s.includes(i) && x !== v)) m = m.map((x, i) => (s.includes(i) ? x : v));
    }
    if (m !== mapping) mapping = m;
  });

  const mixColor = (n) => toolFor(n - 1)?.color || filaments[n - 1]?.color || null;

  function onEdit(e) {
    if ('parts' in e) {
      partsKey = e.parts;
      const before = partsMax;
      partsMax = e.partsMax || 0;
      growFor(partsMax);
      // fewer filaments in parts and nothing painted: remove the extra ones again
      if (partsMax < before && !paint) {
        const keep = Math.max(0, Math.max(partsMax, mixNeed()) - baseFilaments.length);
        if (extraFilaments.length > keep) {
          extraFilaments = extraFilaments.slice(0, keep);
          mapping = mapping.slice(0, baseFilaments.length + keep);
        }
      }
    }
    if ('edit' in e) edit = e.edit;
    if ('extra' in e) extraEdits = e.extra;
    if (!edit) extraEdits = [];
    if ('outside' in e) editOutside = e.outside;
    if (e.info) editInfo = e.info;
  }

  // another plate: the edit no longer applies
  let editPlate = 1;
  $effect(() => {
    if (plate !== editPlate) {
      editPlate = plate;
      edit = null;
      extraEdits = [];
      editing = false;
      editOutside = false;
      canEdit = false;
      paint = null;
      painting = false;
      canPaint = false;
      extraFilaments = [];
      partsKey = '';
      partsMax = 0;
    }
  });

  // Slicing starts only from the button. wantKey describes the current settings, sentKey the ones of the
  // last slice; if they differ, the result is stale and can't be printed until it's sliced again.
  let sentKey = $state('');
  const wantKey = $derived(
    JSON.stringify({
      printerId,
      useCreator,
      plates: [plate, ...morePlates].sort((a, b) => a - b),
      mapping,
      basic,
      plateType,
      advanced: advancedOn ? advanced : {},
      processProfile,
      filProfileIds,
      filNames,
      edit,
      extraEdits,
      paintVersion: paint ? paintVersion : 0,
      partsKey,
      mixes: validMixes,
      baseFil,
    }),
  );
  const canSlice = $derived(
    !!file &&
      !!printerId &&
      mapping.length > 0 &&
      !editing &&
      !painting &&
      prefill !== 'pending' &&
      (!snapshotWanted() || viewerSettled),
  );
  const stale = $derived(!!sentKey && wantKey !== sentKey); // only another of the chosen plates viewed: same key
  const slicing = $derived(!!sliceId && !!slice && !stale && !['done', 'failed', 'cancelled'].includes(slice.status));

  function sliceNow(then = null) {
    if (!canSlice || slicing) return;
    sentKey = wantKey;
    startSlice(then);
  }

  // print in one step: already sliced → send; otherwise slice, the server starts the job afterwards
  const primary = $derived(printerBusy ? 'queue' : 'print');
  const sendOpts = () =>
    isBambu
      ? { ...options, flow_cali: autoFlow && options.flow_cali }
      : { bed_level: options.bed_level, timelapse: options.timelapse };
  const chain = $derived(slice?.params?.then ?? null);
  const chaining = $derived(
    !!chain && chain.state === 'waiting' && !['failed', 'cancelled'].includes(slice?.status) && !sliceErr,
  );
  const held = $derived(chain?.state === 'held' && !stale ? chain.reason : null);
  const canGo = $derived(ready || (canSlice && !slicing));

  function act(action, plateConfirmed = false) {
    actionsOpen = false;
    if (ready) return send(action, plateConfirmed);
    if (!canSlice || slicing) return;
    if (action === 'print' && printer?.state?.status === 'finished' && !printer.plate_clear && !plateConfirmed) {
      plateAsk = action;
      return;
    }
    plateAsk = null;
    afterSlice = null;
    sliceNow({ action, options: sendOpts(), plate_confirmed: plateConfirmed });
  }

  function preview() {
    if (result && !stale) {
      view = 'layers';
      return;
    }
    if (!canSlice || slicing) return;
    afterSlice = 'preview';
    sliceNow();
  }

  // settings changed after slicing: the old layers no longer apply, back to the model
  $effect(() => {
    if (stale && view === 'layers') view = 'model';
  });

  $effect(() => {
    if (afterSlice === 'preview' && result && !stale) {
      afterSlice = null;
      view = 'layers';
    }
  });

  // the server started it: back to the printers
  let chainDone = 0;
  $effect(() => {
    if (chain?.state !== 'started' || chainDone === sliceId) return;
    chainDone = sliceId;
    linkWish(wishId, chain.jobs?.[0]);
    const n = chain.jobs?.length ?? 1;
    const key = { print: 'print.started', queue: 'print.queued', upload: 'print.uploaded' }[chain.action];
    const warn = chain.short?.length ? chain.short.map(shortText).join(' ') : '';
    if (warn) toast(t('print.started_short', { warn }), { kind: 'error', ms: 7000 });
    else
      toast(n > 1 ? t('print.plates_sent', { n, name: printer?.name ?? '' }) : t(key, { name: printer?.name ?? '' }));
    go('/');
  });

  async function cancelChain() {
    if (!sliceId) return;
    try {
      store.slices[sliceId] = await post(`/slices/${sliceId}/cancel`, {});
      sentKey = '';
    } catch (e) {
      toast(errorText(e), { kind: 'error', ms: 4000 });
    }
  }

  function heldText(code) {
    if (code === 'spool_short') return t('print.held_spool');
    if (code === 'nozzle_too_soft') return t('print.nozzle_too_soft');
    return errorText({ code });
  }

  async function startSlice(then = null) {
    sliceErr = null;
    try {
      localStorage.setItem(
        'plateful-basic',
        JSON.stringify({ quality: basic.quality, strength: basic.strength, finish: basic.finish }),
      );
    } catch {
      /* egal */
    }
    try {
      const paintData = await packPaint();
      const partsData = partsKey ? await viewer?.act('partsPayload') : null;
      const base = baseFil && Number(baseFil.slice(1)) <= validMixes.length ? baseFil : null;
      const s = await post('/slices', {
        file_id: fileId,
        printer_id: printerId,
        plate,
        use_creator: creatorPossible && useCreator,
        basic,
        advanced: advancedOn ? advanced : {},
        process_profile: processProfileId,
        filament_profiles: filProfileIds,
        process_name: processName,
        filament_names: filNames,
        plate_type: plateType,
        mapping,
        thumbnail: snapshotWanted() ? viewer?.snapshot(300) : null,
        // painted but not moved: send the current placement too (Plateful then writes the 3MF itself)
        // STL/OBJ always as shown (otherwise Orca turns it on its own); painted but not moved: placement too
        edit: edit ?? (paintData || partsData || base || file.ext !== '.3mf' ? viewer?.currentEdit() : null),
        paint: paintData,
        parts: partsData,
        mixes: validMixes,
        base_filament: base,
        extra_plates: edit || paintData || partsData || base ? [] : morePlates,
        extra_edits: edit ? extraEdits : [],
        device: onDevice,
        then,
      });
      if (!store.slices[s.id] || store.slices[s.id].status === 'queued') store.slices[s.id] = s;
      for (const g of s.group ?? []) {
        if (!store.slices[g.id]) store.slices[g.id] = { id: g.id, status: 'queued', params: { plate: g.plate } };
      }
      group = s.group ?? [];
      sliceId = s.id;
      // in case the live message came before the answer
      if (s.status !== 'done') {
        setTimeout(() => refreshSlice(s.id), 1500);
        for (const g of group.slice(1)) setTimeout(() => refreshSlice(g.id, true), 2500);
      }
    } catch (e) {
      sliceErr = e;
    }
  }

  async function refreshSlice(id, extra = false) {
    if (extra ? !group.some((g) => g.id === id) : id !== sliceId) return;
    // with "Print" in one step: keep looking until the server has started it (in case the live channel is gone)
    const open = (x) =>
      x &&
      (!['done', 'failed', 'cancelled'].includes(x.status) ||
        (x.status === 'done' && x.params?.then?.state === 'waiting'));
    if (store.slices[id] && !open(store.slices[id])) return;
    try {
      store.slices[id] = await get(`/slices/${id}`);
    } catch {
      /* egal */
    }
    if (open(store.slices[id])) setTimeout(() => refreshSlice(id, extra), 4000);
  }

  function sliceErrorText() {
    if (sliceErr) return errorText(sliceErr);
    if (slice?.status === 'failed') {
      let e = null;
      try {
        e = JSON.parse(slice.error);
      } catch {
        /* egal */
      }
      return errorText({ code: e?.code || 'slice_failed' });
    }
    return '';
  }

  // cut: split in the browser, put it into the library as a new 3MF, then go on with the new file
  let cutting = $state(false);
  async function doCut({ z, keep }) {
    if (cutting || !viewer) return;
    cutting = true;
    try {
      const r = await viewer.cut(z);
      if (!r || !r.rings) throw new ApiError(400, 'cut_nothing', null);
      const { flipX, layout, write3mf } = await import('../lib/cut.js');
      const stem = (file?.name || 'Modell').replace(/\.(stl|3mf|obj)$/i, '');
      const parts = [];
      if (keep !== 'upper' && r.lower.length) parts.push({ name: t('cut.lower_name', { name: stem }), pos: r.lower });
      if (keep !== 'lower' && r.upper.length)
        parts.push({ name: t('cut.upper_name', { name: stem }), pos: flipX(r.upper) });
      const data = write3mf(layout(parts, bed));
      const f = await uploadFile(new File([data], `${stem} ${t('cut.suffix')}.3mf`, { type: 'model/3mf' }));
      toast(r.open ? t('cut.open_warn', { n: r.open }) : t('cut.done'), { ms: r.open ? 5000 : 2500 });
      editing = false;
      go(`/print/${f.id}`);
    } catch (e) {
      toast(errorText(e), { kind: 'error', ms: 4000 });
    } finally {
      cutting = false;
    }
  }

  // for the layer preview: colour, material and slot of each filament as mapped (lib/layerColors.js)
  const layerFilaments = $derived(
    filaments.map((f, i) => {
      const tl = toolFor(i);
      return { color: tl?.color || f.color || null, type: tl?.type || f.type || null, slot: tl?.label || null };
    }),
  );

  function toolFor(i) {
    return (printer?.state?.tools ?? []).find((x) => x.index === mapping[i]);
  }

  function setTool(i, idx) {
    mapping[i] = idx;
    picking = null;
  }

  function setFilProfile(i, id) {
    const next = [...filProfiles];
    next[i] = id;
    filProfiles = next;
    picking = null;
    filSearch = '';
  }

  function profileName(id) {
    if (isSys(id)) return id.slice(4);
    return ownProfiles.find((x) => x.id === id)?.name ?? '';
  }

  async function send(action, plateConfirmed = false, shortOk = false) {
    if (!result) return;
    if (action === 'print' && printer?.state?.status === 'finished' && !printer.plate_clear && !plateConfirmed) {
      plateAsk = action;
      return;
    }
    plateAsk = null;
    if (action !== 'upload' && short.length && !shortOk) {
      shortAsk = { action, plateConfirmed };
      return;
    }
    shortAsk = null;
    sending = action;
    try {
      const opts = sendOpts();
      const job = await post('/jobs', { slice_id: sliceId, action, plate_confirmed: plateConfirmed, options: opts });
      upsertJob(job);
      await linkWish(wishId, job.id);
      // further plates: one after another through the queue
      const rest = groupDone ? group.slice(1) : []; // with many copies the same slice can appear more than once
      for (const g of rest) {
        upsertJob(
          await post('/jobs', { slice_id: g.id, action: action === 'upload' ? 'upload' : 'queue', options: opts }),
        );
      }
      const key = { print: 'print.started', queue: 'print.queued', upload: 'print.uploaded' }[action];
      toast(
        rest.length
          ? t('print.plates_sent', { n: rest.length + 1, name: printer.name })
          : t(key, { name: printer.name }),
      );
      go('/');
    } catch (e) {
      if (e.code === 'plate_not_clear') plateAsk = action;
      else toast(errorText(e), { kind: 'error', ms: 4500 });
    } finally {
      sending = '';
    }
  }

  const qualityOpts = $derived(['fast', 'standard', 'fine'].map((v) => ({ value: v, label: t(`print.q.${v}`) })));
  const supportOpts = $derived(['off', 'auto', 'everywhere'].map((v) => ({ value: v, label: t(`print.s.${v}`) })));
  const adhesionOpts = $derived(['auto', 'on', 'off'].map((v) => ({ value: v, label: t(`print.a.${v}`) })));
  const strengthOpts = $derived(['light', 'normal', 'strong'].map((v) => ({ value: v, label: t(`print.st.${v}`) })));
  const creatorOpts = $derived([
    { value: true, label: t('print.creator_yes') },
    { value: false, label: t('print.creator_no') },
  ]);
  const moreSummary = $derived(
    creatorPossible && useCreator
      ? ''
      : [
          t('print.more_sum', {
            brim: t(`print.a.${basic.adhesion}`).toLowerCase(),
            strength: t(`print.st.${basic.strength}`),
          }),
          advancedOn && Object.keys(advanced).length ? t('adv.changed', { n: Object.keys(advanced).length }) : '',
        ]
          .filter(Boolean)
          .join(' · '),
  );
  const printerBusy = $derived(['printing', 'paused', 'preparing'].includes(printer?.state?.status));
  const printerOffline = $derived(printer?.state?.status === 'offline');
  // pre-print check (lib/precheck.js): the filaments this print uses, with the slot each one comes from
  const checkFilaments = $derived(
    shownIdx
      .filter((i) => !used || used.includes(i))
      .map((i) => ({
        i,
        type: (pool ? null : toolFor(i)?.type) || filaments[i]?.type || null,
        tool: pool ? null : (toolFor(i) ?? null),
      })),
  );
  // how long a spool has been open comes from Spoolman: only load it when a slot names its spool
  let spoolsAsked = false;
  $effect(() => {
    if (spoolsAsked || spoolStore.loaded || !checkFilaments.some((f) => f.tool?.spool_id)) return;
    spoolsAsked = true;
    loadSpools();
  });
  const fresh = $derived(!!result && !stale);
  const checks = $derived(
    printer
      ? precheck({
          printer: pool
            ? null
            : {
                protocol: printer.protocol,
                enclosed: enclosed(printer.model, model),
                plates: model?.plates ?? [],
                fixedLanes: fixedLanes(printer),
              },
          plate: pool ? null : plateType,
          filaments: checkFilaments,
          tools: pool ? [] : tools,
          smart,
          smartOff,
          basic,
          warnings: fresh ? (result.warnings ?? []) : [],
          short: fresh ? short.map((f) => ({ spool_id: f.spool_id, missing: grams(f.missing), slot: f.slot })) : [],
          spools: spoolStore.spools,
          now: Date.now(),
        })
      : [],
  );
  let checksShown = $state(0);
  function fixCheck(fix) {
    if (fix.plate) plateType = fix.plate;
    else if (fix.lanes) mapping = ownLanes(mapping, tools);
    else if (fix.tool != null) mapping[fix.filament] = fix.tool;
    else if (fix.basic) {
      for (const [k, v] of Object.entries(fix.basic)) {
        basic[k] = v;
        if (k in manual) manual[k] = true;
      }
    }
  }
  function toChecks() {
    document.getElementById('precheck')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
  const finishedJob = $derived(
    (printer?.state?.job_name || printer?.state?.job_file || '')
      .replace(/\.(gcode\.3mf|gcode|3mf)$/i, '')
      .replace(/_\d+$/, ''),
  );
</script>

<Page
  title={file?.name?.replace(/\.(stl|3mf|obj)$/i, '') ?? t('print.title')}
  backTo="/print"
  backLabel={t('print.title')}
  wide
  fit
>
  {#if loadError}
    <EmptyState icon="cube" title={errorText(loadError)} />
  {:else if !file}
    <div class="loading"><span class="spin"></span></div>
  {:else}
    {#if wishId}<WishNote id={wishId} />{/if}
    <div class="layout">
      <div class="left" class:editing={editing || painting}>
        <div class="viewbar">
          {#if painting}
            <span class="editing">{t('paint.title')}</span>
            <button type="button" class="done" onclick={stopPainting}>{t('edit.done')}</button>
          {:else if editing}
            <span class="editing">{t('edit.title')}</span>
            <button type="button" class="done" onclick={() => (editing = false)} disabled={editOutside}>
              {t('edit.done')}
            </button>
          {:else}
            {#if result && sliceId}
              <div class="viewswitch">
                <Segmented
                  options={[
                    { value: 'model', label: t('layers.model') },
                    { value: 'layers', label: t('layers.title') },
                  ]}
                  bind:value={view}
                  label={t('layers.view')}
                />
              </div>
            {/if}
            {#if canPaint && view === 'model' && !morePlates.length}
              <button
                type="button"
                class="editbtn"
                class:mod={!!paint}
                onclick={() => {
                  view = 'model';
                  painting = true;
                }}
              >
                <Icon name="paintbrush" size={16} stroke={2} />{paint ? t('paint.painted') : t('paint.start')}
              </button>
            {/if}
            {#if canEdit && view === 'model' && !morePlates.length}
              <button
                type="button"
                class="editbtn"
                class:mod={!!edit || !!partsKey}
                onclick={() => {
                  editFull = 'rotate';
                  editing = true;
                }}
              >
                <Icon name="cube" size={16} stroke={2} />{edit || partsKey ? t('edit.edited') : t('edit.start')}
              </button>
            {/if}
          {/if}
        </div>
        {#if view === 'layers' && result && sliceId && !editing && !painting}
          {#key sliceId}
            <LayerView {sliceId} {bed} filaments={layerFilaments} />
          {/key}
        {/if}
        <div class="modelwrap" class:hidden={view === 'layers' && result && sliceId && !editing && !painting}>
          {#key `${plate}:${bed}`}
            <ModelView
              bind:this={viewer}
              sceneUrl={`/api/files/${fileId}/scene?plate=${plate}`}
              bind:editing
              bind:editFull
              quick={canEdit && view === 'model' && !morePlates.length}
              multiPlate={file.ext === '.3mf' && plates.length > 1}
              {edit}
              onedit={onEdit}
              {painting}
              {paint}
              onpaint={onPaint}
              url={`/api/files/${fileId}/model`}
              ext={file.ext}
              {bed}
              colors={filaments.map((f, i) => toolFor(i)?.color || f.color)}
              fallback={thumbUrl}
              placeholder={thumbUrl || `/api/files/${fileId}/thumb.png`}
              onready={() => {
                canEdit = !!viewer?.canEdit();
                canPaint = !!viewer?.canPaint();
                setTimeout(() => (viewerSettled = true), 50);
                setTimeout(async () => {
                  await autoOrient();
                  runDetect();
                }, 60);
              }}
              onfail={() => (viewerSettled = true)}
            />
          {/key}
        </div>
        {#if painting}
          <PaintPanel {viewer} {tools} baseTool={mapping[0] ?? null} {colorOf} canUndo={paintUndo} />
        {/if}
        {#if editing && editFull}
          <EditPanel
            start={editFull}
            {viewer}
            info={editInfo}
            outside={editOutside}
            changed={!!edit}
            plates={edit ? extraEdits.length + 1 : 1}
            project={file.ext === '.3mf'}
            oncut={doCut}
            {cutting}
            filaments={Math.min(16, Math.max(filaments.length, tools.length))}
            mixes={validMixes.length}
          />
        {/if}

        {#if sentKey && !stale && result && !slicing}
          <section class="summary" aria-live="polite">
            <div class="stats">
              <div class="stat">
                <Icon name="clock" size={20} />
                <span class="v">{duration(result.seconds)}</span>
                <span class="k">
                  {end
                    ? end.days > 0
                      ? t('printers.done_at_tomorrow', { time: end.time })
                      : t('printers.done_at', { time: end.time })
                    : t('print.time')}
                </span>
              </div>
              <div class="stat">
                <Icon name="scale" size={20} />
                <span class="v">{grams(result.grams_total)}</span>
                <span class="k">{t('print.weight')}</span>
              </div>
              <div class="stat">
                <Icon name="layers" size={20} />
                <span class="v">
                  {result.height ? `${String(Math.round(result.height * 10) / 10).replace('.', ',')} mm` : '–'}
                </span>
                <span class="k">{t('print.layers', { n: result.layers ?? '–' })}</span>
              </div>
            </div>
            {#if cost?.cost && cost.energy_cost}
              <p class="cost">
                {t('print.cost_total', {
                  total: money(cost.cost_total, cost.currency),
                  filament: money(cost.cost, cost.currency),
                  power: money(cost.energy_cost, cost.currency),
                })}
              </p>
            {:else if cost?.cost}
              <p class="cost">{t('print.cost', { cost: money(cost.cost, cost.currency) })}</p>
            {/if}
            {#if sliceTime}
              <p class="cost slicetime">{t(sliceTime.key, sliceTime.vars)}</p>
            {/if}
            {#if (result.grams?.filter((g) => g > 0).length ?? 0) > 1}
              <div class="per-color">
                {#each result.grams as g, i}
                  {#if g > 0}
                    <span>
                      <i style:background={toolFor(i)?.color || filaments[i]?.color || 'var(--fill)'}></i>{grams(g)}
                    </span>
                  {/if}
                {/each}
              </div>
            {/if}
            {#if groupSlices.length}
              <div class="group">
                {#each groupSlices as g, i (i)}
                  <div class="gline" class:cur={extraEdits.length ? i === 0 : g.plate === plate}>
                    <span>{t('print.plate_n', { n: g.plate })}</span>
                    {#if g.s?.status === 'done'}
                      <span>{duration(g.s.result.seconds)} · {grams(g.s.result.grams_total)}</span>
                    {:else if g.s?.status === 'failed'}
                      <span class="bad">{t('print.slice_failed_short')}</span>
                    {:else}
                      <span class="spin small"></span>
                    {/if}
                  </div>
                {/each}
                {#if groupTotal}
                  <div class="gline total">
                    <span>{t('print.plates_total', { n: groupSlices.length })}</span><span>
                      {duration(groupTotal.seconds)} · {grams(groupTotal.grams)}
                    </span>
                  </div>
                {/if}
              </div>
            {/if}
          </section>
        {/if}
      </div>

      <div class="right">
        <div class="cols">
          {#if plates.length > 1}
            <List header={t('print.plate')} footer={t('print.plates_hint')}>
              <div class="plates">
                {#each plates as p (p.index)}
                  {@const on = p.index === plate || morePlates.includes(p.index)}
                  <div class="platewrap">
                    <button
                      type="button"
                      class="plate"
                      class:sel={p.index === plate}
                      class:also={on && p.index !== plate}
                      onclick={() => showPlate(p.index)}
                    >
                      {#if p.thumbnail}<img src={`/api/files/${fileId}/plates/${p.index}.png`} alt="" />{/if}
                      <span class="plname">
                        <Name name={p.name || t('print.plate_n', { n: p.index })} lines={1} keep={3} />
                      </span>
                    </button>
                    <button
                      type="button"
                      class="pcheck"
                      class:on
                      role="checkbox"
                      aria-checked={on}
                      aria-label={t('print.plate_include', { n: p.index })}
                      onclick={() => togglePlate(p.index)}
                    >
                      {#if on}<Icon name="check" size={13} stroke={3} />{/if}
                    </button>
                  </div>
                {/each}
              </div>
            </List>
          {/if}

          <List header={t('print.job')}>
            {#if !store.printers.length}
              <Row title={t('print.no_printers')} href="#/printers" />
            {:else}
              <Row onclick={() => (printerPick = true)} chevron>
                <span class="jrow">
                  <span class="jk">{t('print.printer')}</span>
                  {#if pool}
                    <span class="jv pool">
                      <span>{t('pool.next_free')}</span><small>
                        {printer ? t('pool.preview_on', { name: printer.name }) : ''}
                      </small>
                    </span>
                  {:else}
                    <span class="jv">
                      {printer?.name ?? '–'}<small class:bad={printerOffline}>
                        {printer ? t(`printers.status.${printer.state?.status ?? 'offline'}`) : ''}
                      </small>
                    </span>
                  {/if}
                </span>
              </Row>
            {/if}
            {#if printer}
              {#each pool ? [] : shownIdx as i (i)}
                {@const f = filaments[i]}
                {@const tl = toolFor(i)}
                <Row
                  onclick={() => (picking = i)}
                  disabled={!tools.length &&
                    !unknownTools.length &&
                    !ownFilaments.length &&
                    !sysProfiles.filaments.length}
                  chevron
                >
                  <span class="jrow" class:unused={used && !used.includes(i)}>
                    <span class="jk">{shownIdx.length > 1 ? t('print.color_n', { n: i + 1 }) : t('print.color')}</span>
                    <span class="jv maprow">
                      {#if shownIdx.length > 1 && f.color}
                        <span class="sw small" style:background={f.color}></span>
                        <Icon name="chevron-right" size={12} stroke={2.4} class="arrow" />
                      {/if}
                      <span
                        class="sw tool"
                        style:background={tl?.color || 'var(--fill)'}
                        style:color={onColor(tl?.color)}
                      >
                        {tl ? (tl.label === 'ext' ? 'E' : tl.label) : '?'}
                      </span>
                      <span class="mtext">
                        <span>{tl ? `${tl.type || '?'}${tl.sub_type ? ` ${tl.sub_type}` : ''}` : '–'}</span>
                        {#if (used && !used.includes(i)) || tl?.loaded === false || filProfiles[i] || tl?.profile?.name || (tl && !tl.type)}
                          <small>
                            {[
                              used && !used.includes(i) ? t('print.unused') : '',
                              tl?.loaded === false ? t('printers.not_loaded') : '',
                              filProfiles[i] ? profileName(filProfiles[i]) : tl?.profile?.name || '',
                              tl && !tl.type ? t('slots.set') : '',
                            ]
                              .filter(Boolean)
                              .join(' · ')}
                          </small>
                        {/if}
                      </span>
                    </span>
                  </span>
                </Row>
              {/each}
              <Row>
                <span class="jrow">
                  <span class="jk">{t('print.bed')}<HelpButton key="bed" title={t('print.bed')} /></span>
                  <select class="inline-select" bind:value={plateType} aria-label={t('print.bed')}>
                    {#each model?.plates ?? [] as pl (pl)}
                      <option value={pl}>{t(`print.plates.${pl}`)}</option>
                    {/each}
                  </select>
                </span>
              </Row>
            {/if}
          </List>

          {#if pool && printer}
            <PoolTarget
              bind:this={poolTarget}
              printers={store.printers}
              {filaments}
              shown={shownIdx}
              {mapping}
              {tools}
            />
          {/if}

          {#if printer}
            <List
              header={t('print.settings')}
              footer={creatorPossible && useCreator
                ? t(creatorForeign ? 'print.creator_foreign' : 'print.creator_text', {
                    name: analysis.process_name || analysis.creator_printer || '3MF',
                    printer: analysis.creator_printer || '',
                  })
                : ''}
            >
              <div class="pad stack">
                <NextHint
                  {fileId}
                  ready={!!file && !prefill}
                  onapply={takeNext}
                  onundo={undoNext}
                  {printerId}
                  material={tools.find((x) => x.index === mapping[0])?.type}
                  hole={advanced.xy_hole_compensation}
                />
                {#if creatorPossible}
                  <label>
                    {t('print.creator_title')}<Segmented
                      options={creatorOpts}
                      bind:value={useCreator}
                      label={t('print.creator_title')}
                    />
                  </label>
                {/if}
                {#if !(creatorPossible && useCreator)}
                  <PurposeChips
                    bind:basic
                    withQuality={!processProfile}
                    types={shownIdx.map((i) => toolFor(i)?.type || filaments[i]?.type)}
                  />
                  {#if !processProfile}
                    <div class="field">
                      <span>{t('print.quality')}<HelpButton key="quality" title={t('print.quality')} /></span><Segmented
                        options={qualityOpts}
                        bind:value={basic.quality}
                        label={t('print.quality')}
                      />
                    </div>
                  {/if}
                  <div class="field">
                    <span>
                      {t('print.supports')}<HelpButton key="supports" title={t('print.supports')} />
                    </span><Segmented
                      options={supportOpts}
                      bind:value={basic.supports}
                      onchange={() => (manual.supports = true)}
                      label={t('print.supports')}
                    />
                  </div>
                  {#if smart}
                    <p class="smart">
                      <Icon name="sparkles" size={15} stroke={2} />
                      <span>
                        {#if oriented}{t('smart.oriented')}
                          <button type="button" class="link" onclick={undoOrient}>
                            {t('smart.orient_undo')}
                          </button>{' '}{/if}{smartText}
                        {#if basic.supports !== smart.supports || basic.adhesion !== smartAdhesion}
                          <button type="button" class="link" onclick={applySmart}>{t('smart.apply')}</button>
                        {/if}
                      </span>
                    </p>
                  {/if}
                {/if}
              </div>
              <button type="button" class="morebtn" aria-expanded={moreOpen} onclick={toggleMore}>
                <span>{t('print.more')}</span>
                <span class="moresum">{moreOpen ? '' : moreSummary}</span>
                <Icon name="chevron-down" size={16} stroke={2.2} class={moreOpen ? 'flip' : ''} />
              </button>
            </List>

            {#if moreOpen}
              {#if !(creatorPossible && useCreator)}
                <List>
                  <div class="pad stack">
                    <div class="field">
                      <span>
                        {t('print.adhesion')}<HelpButton key="adhesion" title={t('print.adhesion')} />
                      </span><Segmented
                        options={adhesionOpts}
                        bind:value={basic.adhesion}
                        onchange={() => (manual.adhesion = true)}
                        label={t('print.adhesion')}
                      />
                    </div>
                    <div class="field">
                      <span>
                        {t('print.strength')}<HelpButton key="strength" title={t('print.strength')} />
                      </span><Segmented
                        options={strengthOpts}
                        bind:value={basic.strength}
                        label={t('print.strength')}
                      />
                    </div>
                    {#if ownProcesses.length || sysProfiles.processes.length}
                      <label>
                        {t('profiles.process_profile')}
                        <select class="select" bind:value={processProfile} aria-label={t('profiles.process_profile')}>
                          <option value={null}>{t('profiles.process_none')}</option>
                          {#if ownProcesses.length}
                            <optgroup label={t('profiles.own')}>
                              {#each ownProcesses as op (op.id)}<option value={op.id}>{op.name}</option>{/each}
                            </optgroup>
                          {/if}
                          {#if sysProfiles.processes.length}
                            <optgroup label={t('profiles.orca')}>
                              {#each sysProfiles.processes as sp (sp.name)}<option value={'sys:' + sp.name}>
                                  {sp.name}
                                </option>{/each}
                            </optgroup>
                          {/if}
                        </select>
                      </label>
                    {/if}
                  </div>
                </List>
              {/if}

              <MixPanel bind:mixes bind:base={baseFil} count={filaments.length} colorOf={mixColor} onneed={growFor} />

              {#if hasOptions}
                <List header={t('print.options')}>
                  <Row title={t('print.bed_level')}>
                    {#snippet trailing()}<Switch
                        bind:checked={options.bed_level}
                        label={t('print.bed_level')}
                      />{/snippet}
                  </Row>
                  {#if autoFlow}
                    <Row
                      title={t('print.flow_cali')}
                      subtitle={t(usesPa ? 'print.flow_cali_pa' : 'print.flow_cali_sub')}
                    >
                      {#snippet trailing()}<Switch
                          bind:checked={options.flow_cali}
                          label={t('print.flow_cali')}
                        />{/snippet}
                    </Row>
                  {/if}
                  <Row title={t('print.timelapse')}>
                    {#snippet trailing()}<Switch
                        bind:checked={options.timelapse}
                        label={t('print.timelapse')}
                      />{/snippet}
                  </Row>
                </List>
              {/if}

              {#if !(creatorPossible && useCreator)}
                <List footer={advancedOn ? t('adv.hint') : ''}>
                  <Row
                    title={t('adv.title')}
                    subtitle={advancedOn && Object.keys(advanced).length
                      ? t('adv.changed', { n: Object.keys(advanced).length })
                      : ''}
                  >
                    {#snippet trailing()}<Switch
                        bind:checked={advancedOn}
                        onchange={toggleAdvanced}
                        label={t('adv.title')}
                      />{/snippet}
                  </Row>
                </List>
                {#if advancedOn}
                  <AdvancedSettings
                    {printerId}
                    {basic}
                    {plateType}
                    tool={mapping[0] ?? 0}
                    processProfile={processProfileId}
                    filamentProfile={filProfileIds[0]}
                    {processName}
                    filamentName={filNames[0]}
                    bind:values={advanced}
                  />
                {/if}
              {/if}
            {/if}
          {/if}
          <PreCheck items={checks} onfix={fixCheck} bind:count={checksShown} />
        </div>
      </div>
    </div>

    <div class="go" class:hidden={editing || painting}>
      <p class="status" aria-live="polite">
        {#if chaining}
          <span class="spin small"></span>
          <span>
            {slice?.status === 'done'
              ? t('print.chain_starting')
              : slice?.status === 'device'
                ? t('print.chain_device')
                : t(`print.chain_${chain.action}`)}
          </span>
        {:else if slicing}
          <span class="spin small"></span>
          <span>
            {slice?.status === 'queued'
              ? t('print.slice_queued')
              : slice?.status === 'device'
                ? t('print.slicing_device')
                : t('print.slicing')}
          </span>
        {:else if sliceErrorText() && !stale}
          <span class="bad"><Icon name="warning" size={16} stroke={2} />{sliceErrorText()}</span>
        {:else if held}
          <span class="warn">
            <Icon name="warning" size={16} stroke={2} />{t('print.held', { reason: heldText(held) })}
          </span>
        {:else if pool && !(result && !stale)}
          <span>{t('pool.ready_text')}</span>
        {:else if printerOffline}
          <span>{t('print.offline')}</span>
        {:else if result && !stale}
          <span class="sum">
            {duration(groupTotal?.seconds ?? result.seconds)} · {grams(groupTotal?.grams ?? result.grams_total)}{end &&
            !groupTotal
              ? ` · ${end.days > 0 ? t('printers.done_at_tomorrow', { time: end.time }) : t('printers.done_at', { time: end.time })}`
              : ''}
          </span>
        {:else if stale}
          <span>{t('print.slice_stale')}</span>
        {:else}
          <span>{t(primary === 'queue' ? 'print.ready_queue' : 'print.ready')}</span>
        {/if}
        {#if checksShown && !chaining && !slicing}
          <button
            type="button"
            class="checkchip"
            onclick={toChecks}
            aria-label={`${t('precheck.title')}: ${checksShown === 1 ? t('precheck.count_one') : t('precheck.count', { n: checksShown })}`}
          >
            <Icon name="warning" size={14} stroke={2.2} />{checksShown}
          </button>
        {/if}
      </p>
      <div class="go-row" class:two={chaining || pool}>
        {#if chaining}
          <Button kind="secondary" onclick={cancelChain}>{t('common.cancel')}</Button>
          <Button full disabled>{t(`print.chain_btn_${chain.action}`)}</Button>
        {:else if pool}
          <Button
            kind="secondary"
            disabled={!(result && !stale) && (!canSlice || slicing)}
            busy={slicing && afterSlice === 'preview'}
            onclick={preview}
          >
            <Icon name="eye" size={18} stroke={2} />{t('print.preview')}
          </Button>
          <Button full disabled={!canSlice || enqueuing} busy={enqueuing} onclick={enqueue}>
            <Icon name="layers" size={18} stroke={2.2} />{t('pool.enqueue')}
          </Button>
        {:else}
          <Button
            kind="secondary"
            disabled={!(result && !stale) && (!canSlice || slicing)}
            busy={slicing && afterSlice === 'preview'}
            onclick={preview}
          >
            <Icon name="eye" size={18} stroke={2} />{t('print.preview')}
          </Button>
          <Button full disabled={!canGo || printerOffline} busy={sending === primary} onclick={() => act(primary)}>
            <Icon name="play" size={18} stroke={2.2} />{t(primary === 'queue' ? 'print.queue' : 'print.go')}
          </Button>
          <Button kind="secondary" aria-label={t('print.more_actions')} onclick={() => (actionsOpen = true)}>
            <Icon name="more" size={20} stroke={2.6} />
          </Button>
        {/if}
      </div>
    </div>
  {/if}
</Page>

<Sheet open={printerPick} title={t('print.printer')} onclose={() => (printerPick = false)}>
  {#if store.printers.length > 1}
    <List>
      <Row
        onclick={() => {
          pool = true;
          printerPick = false;
        }}
      >
        <span class="prow">
          <span class="pname">{t('pool.next_free')}</span>
          <span class="psub">{t('pool.next_free_sub')}</span>
        </span>
        {#snippet trailing()}
          {#if pool}<Icon name="check" size={20} stroke={2.4} class="tick" />{/if}
        {/snippet}
      </Row>
    </List>
  {/if}
  <List>
    {#each store.printers as p (p.id)}
      <Row
        onclick={() => {
          choosePrinter(p.id);
          pool = false;
          printerPick = false;
        }}
      >
        <span class="prow">
          <span class="pname">{p.name}</span>
          <span class="psub">{modelLabel(p.model)} · {t(`printers.status.${p.state?.status ?? 'offline'}`)}</span>
        </span>
        {#snippet trailing()}
          {#if p.id === printerId && !pool}<Icon name="check" size={20} stroke={2.4} class="tick" />{/if}
        {/snippet}
      </Row>
    {/each}
  </List>
</Sheet>

<Sheet open={actionsOpen} title={t('print.more_actions')} onclose={() => (actionsOpen = false)}>
  <List footer={t('print.actions_hint')}>
    {#if primary !== 'queue'}
      <Row title={t('print.queue')} subtitle={t('print.queue_text')} disabled={!canGo} onclick={() => act('queue')} />
    {/if}
    <Row
      title={t('print.upload')}
      subtitle={t('print.upload_text')}
      disabled={!canGo || printerOffline}
      onclick={() => act('upload')}
    />
  </List>
</Sheet>

<Sheet
  open={picking != null}
  title={tools.length ? t('print.pick_tool') : t('profiles.filament_profile')}
  onclose={() => {
    picking = null;
    filSearch = '';
  }}
>
  {#if tools.length}
    <List>
      {#each tools as tl (tl.index)}
        <Row onclick={() => setTool(picking, tl.index)}>
          <span class="maprow">
            <span class="sw tool" style:background={tl.color || 'var(--fill)'} style:color={onColor(tl.color)}>
              {tl.label === 'ext' ? 'E' : tl.label}
            </span>
            <span class="mtext">
              <span>{tl.type || '?'}{tl.sub_type ? ` ${tl.sub_type}` : ''}</span>
              <small>
                {tl.label === 'ext' ? t('printers.external') : tl.label}{tl.vendor
                  ? ` · ${tl.vendor}`
                  : ''}{tl.loaded === false ? ` · ${t('printers.not_loaded')}` : ''}
              </small>
            </span>
          </span>
          {#snippet trailing()}
            {#if picking != null && mapping[picking] === tl.index}<Icon
                name="check"
                size={20}
                stroke={2.4}
                class="tick"
              />{/if}
          {/snippet}
        </Row>
      {/each}
    </List>
  {/if}
  {#if unknownTools.length}
    <List header={t('print.unknown_tools')} footer={t('print.unknown_tools_hint')}>
      {#each unknownTools as tl (tl.index)}
        <Row
          onclick={() => {
            picking = null;
            slotFor = tl;
          }}
        >
          <span class="maprow">
            <span class="sw tool" style:background="var(--fill)">{tl.label === 'ext' ? 'E' : tl.label}</span>
            <span class="mtext">
              <span class="set">{t('slots.set')}</span>
              <small>{tl.label === 'ext' ? t('printers.external') : tl.label}</small>
            </span>
          </span>
        </Row>
      {/each}
    </List>
  {/if}
  {#if (ownFilaments.length || sysProfiles.filaments.length) && picking != null}
    <List header={t('profiles.filament_profile')}>
      <Row onclick={() => setFilProfile(picking, null)}>
        <span class="mtext"><span>{t('profiles.auto')}</span></span>
        {#snippet trailing()}
          {#if !filProfiles[picking]}<Icon name="check" size={20} stroke={2.4} class="tick" />{/if}
        {/snippet}
      </Row>
      {#each ownFilaments as fp (fp.id)}
        <Row onclick={() => setFilProfile(picking, fp.id)}>
          <span class="mtext">
            <span>{fp.name}</span>
            <small>{[fp.material, fp.owner].filter(Boolean).join(' · ')}</small>
          </span>
          {#snippet trailing()}
            {#if filProfiles[picking] === fp.id}<Icon name="check" size={20} stroke={2.4} class="tick" />{/if}
          {/snippet}
        </Row>
      {/each}
    </List>
    {#if sysProfiles.filaments.length}
      <input
        class="select fsearch"
        type="search"
        bind:value={filSearch}
        placeholder={t('profiles.orca_search')}
        aria-label={t('profiles.orca_search')}
      />
      <List header={t('profiles.orca')} footer={filSearch ? '' : t('profiles.orca_hint')}>
        {#each sysFilChoices as sf (sf.name)}
          <Row onclick={() => setFilProfile(picking, 'sys:' + sf.name)}>
            <span class="mtext">
              <span>{sf.name}</span>
              <small>{[sf.type, sf.vendor].filter(Boolean).join(' · ')}</small>
            </span>
            {#snippet trailing()}
              {#if filProfiles[picking] === 'sys:' + sf.name}<Icon
                  name="check"
                  size={20}
                  stroke={2.4}
                  class="tick"
                />{/if}
            {/snippet}
          </Row>
        {:else}
          <p class="sheet-text">{t('profiles.orca_none')}</p>
        {/each}
      </List>
    {/if}
  {/if}
</Sheet>

{#if printerId}<SlotFilament {printerId} bind:tool={slotFor} />{/if}

<Sheet open={!!plateAsk} title={t('print.plate_title')} onclose={() => (plateAsk = null)}>
  <p class="sheet-text">{t('print.plate_text', { name: printer?.name ?? '', job: finishedJob || '…' })}</p>
  {#snippet actions()}
    <Button size="lg" full busy={!!sending} onclick={() => act(plateAsk, true)}>{t('print.plate_yes')}</Button>
  {/snippet}
</Sheet>

<Sheet open={!!shortAsk} title={t('print.short_title')} onclose={() => (shortAsk = null)}>
  {#each short as f (f.spool_id)}
    <p class="sheet-text short-line"><Icon name="warning" size={18} stroke={2} />{shortText(f)}</p>
  {/each}
  <p class="sheet-text">{t('print.short_text')}</p>
  {#snippet actions()}
    <Button
      size="lg"
      full
      busy={!!sending}
      onclick={() => shortAsk && send(shortAsk.action, shortAsk.plateConfirmed, true)}
    >
      {t(shortAsk?.action === 'queue' ? 'print.short_queue' : 'print.short_go')}
    </Button>
  {/snippet}
</Sheet>

<style>
  .sheet-text.short-line {
    display: flex;
    gap: 8px;
    align-items: flex-start;
    color: var(--warning, #ff9500);
    font-weight: 600;
  }
  .layout {
    display: grid;
    /* minmax(0, …): otherwise wide content (plate strip) stretches the column and the whole page on phones */
    grid-template-columns: minmax(0, 1fr);
    gap: 24px;
  }
  @media (min-width: 900px) {
    .layout {
      grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr);
      align-items: start;
    }
  }
  /* wide windows: model large, settings on the right with a fixed width */
  @media (min-width: 1300px) {
    .layout {
      grid-template-columns: minmax(0, 1fr) minmax(380px, 460px);
      gap: 32px;
    }
    .left :global(.view) {
      max-height: 72dvh;
    }
  }
  /* ultrawide: settings in two or three columns side by side instead of one long list */
  @media (min-width: 1900px) {
    .layout {
      grid-template-columns: minmax(0, 1fr) minmax(780px, 940px);
    }
    .cols {
      columns: 2;
      column-gap: 24px;
    }
    .cols > :global(*) {
      break-inside: avoid;
    }
    .left :global(.view) {
      max-height: 80dvh;
    }
    /* print buttons below the settings instead of across the whole width */
    .go {
      max-width: 940px;
      margin-left: auto;
    }
  }
  @media (min-width: 2800px) {
    .layout {
      grid-template-columns: minmax(0, 1fr) minmax(1180px, 1420px);
    }
    .cols {
      columns: 3;
    }
    .go {
      max-width: 1420px;
    }
  }
  @media (min-width: 900px) {
    .left {
      position: sticky;
      top: 64px;
    }
    /* while editing the panel is taller than the screen */
    .left.editing {
      position: static;
    }
  }
  /* two columns in a window that is tall enough: the page does not scroll (Page fit), the plate stays
     on the left and fills the height, only the settings on the right scroll inside themselves */
  @media (min-width: 900px) and (min-height: 520px) {
    .layout {
      flex: 1 1 0;
      min-height: 0;
      grid-template-rows: minmax(0, 1fr);
      align-items: stretch;
    }
    .left,
    .left.editing {
      position: static;
      display: flex;
      flex-direction: column;
      min-height: 0;
      /* only when the edit panel or the summary need more than the window */
      overflow-y: auto;
      overscroll-behavior: contain;
    }
    .left > :global(*) {
      flex: none;
    }
    .left > .modelwrap:not(.hidden),
    .left > :global(.wrap) {
      flex: 1 1 0;
      min-height: 260px;
      display: flex;
      flex-direction: column;
    }
    .left :global(.view) {
      flex: 1 1 0;
      min-height: 0;
      aspect-ratio: auto;
      max-height: none;
    }
    .right {
      min-height: 0;
      overflow-y: auto;
      overscroll-behavior: contain;
      /* room for focus rings and shadows of the lists */
      margin: 0 -4px;
      padding: 0 4px 8px;
    }
    .go.go {
      position: static;
    }
  }
  .viewbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: center;
    gap: 8px;
    min-height: 34px;
    margin-bottom: 10px;
  }
  .viewswitch {
    flex: 1;
    max-width: 240px;
  }
  .editbtn,
  .done {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    border: 0;
    border-radius: 10px;
    padding: 7px 12px;
    background: var(--fill);
    font-size: 14px;
    white-space: nowrap;
  }
  .editbtn.mod {
    color: var(--accent);
    font-weight: 600;
  }
  .editing {
    flex: 1;
    font-weight: 600;
  }
  .done {
    background: var(--accent);
    color: #fff;
    font-weight: 600;
  }
  .done:disabled {
    opacity: 0.45;
  }
  /* stays mounted: snapshot() needs the model for the preview image */
  .modelwrap.hidden {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    opacity: 0;
    pointer-events: none;
  }
  .summary {
    margin-top: 16px;
    padding: 16px;
    border-radius: var(--r-lg);
    background: var(--surface);
    box-shadow: var(--shadow-sm);
    display: flex;
    flex-direction: column;
    justify-content: center;
  }
  .stats {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
  }
  .stat {
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    gap: 2px;
    color: var(--text-2);
  }
  .stat .v {
    font-size: 20px;
    font-weight: 700;
    color: var(--text);
    font-variant-numeric: tabular-nums;
  }
  .stat .k {
    font-size: 12px;
  }
  .per-color {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 6px 14px;
    margin-top: 12px;
    font-size: 13px;
    color: var(--text-2);
  }
  .per-color span {
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .per-color i {
    width: 12px;
    height: 12px;
    border-radius: 50%;
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 15%, transparent);
  }
  .cost {
    margin: 10px 0 0;
    text-align: center;
    font-size: 13px;
    color: var(--text-2);
  }
  /* how long slicing took: right under the cost as one block, always one line (phones too) */
  .cost + .slicetime {
    margin-top: 2px;
  }
  .slicetime {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .err.short {
    margin: 8px 0 0;
    font-size: 13px;
    color: var(--warning, #ff9500);
  }
  .err {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 10px;
    color: var(--text-2);
  }
  .err {
    color: var(--danger);
  }
  .pad {
    padding: 12px 16px;
  }
  .stack {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }
  .stack label,
  .stack .field {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 13px;
    color: var(--text-2);
  }
  .prow,
  .mtext {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .pname {
    font-size: 17px;
  }
  .psub,
  .mtext small {
    font-size: 13px;
    color: var(--text-2);
  }
  .maprow {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .sw {
    width: 26px;
    height: 26px;
    border-radius: 50%;
    flex: none;
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 15%, transparent);
  }
  .sw.tool {
    width: 32px;
    height: 32px;
    display: grid;
    place-items: center;
    font-size: 11px;
    font-weight: 700;
  }
  .maprow :global(.arrow) {
    color: var(--text-3);
    margin: 0 -4px;
  }
  :global(.tick) {
    color: var(--accent);
  }
  .mtext .set {
    color: var(--accent);
  }
  .plates {
    display: flex;
    gap: 10px;
    overflow-x: auto;
    padding: 12px;
  }
  .plate {
    flex: none;
    width: 96px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    padding: 6px;
    border-radius: var(--r);
    border: 2px solid transparent;
    background: var(--fill);
    color: inherit;
    font-size: 12px;
  }
  .plname {
    max-width: 100%;
    min-width: 0;
  }
  /* without a picture the name is at the top: keep it clear of the tick */
  .plate:not(:has(img)) .plname {
    align-self: stretch;
    padding-right: 22px;
  }
  .platewrap {
    position: relative;
    flex: none;
  }
  .pcheck {
    position: absolute;
    top: 4px;
    right: 4px;
    width: 22px;
    height: 22px;
    display: grid;
    place-items: center;
    padding: 0;
    border-radius: 50%;
    border: 1.5px solid var(--text-3, #8e8e93);
    background: var(--surface);
    color: #fff;
  }
  .pcheck.on {
    border-color: var(--accent);
    background: var(--accent);
  }
  .plate.also {
    border-color: var(--accent-soft);
  }
  .group {
    margin-top: 12px;
    padding-top: 10px;
    border-top: 0.5px solid var(--separator);
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 14px;
  }
  .gline {
    display: flex;
    justify-content: space-between;
    align-items: center;
    color: var(--text-2);
    font-variant-numeric: tabular-nums;
  }
  .gline.cur {
    color: var(--text);
  }
  .gline.total {
    color: var(--text);
    font-weight: 600;
  }
  .gline .bad {
    color: var(--red, #e5484d);
  }
  .plate.sel {
    border-color: var(--accent);
    background: var(--accent-soft);
  }
  .plate img {
    width: 80px;
    height: 80px;
    object-fit: contain;
  }
  .fsearch {
    margin: 16px 0 8px;
  }
  .select {
    width: 100%;
    height: 44px;
    padding: 0 12px;
    border-radius: 10px;
    border: 0;
    background: var(--fill);
    font-size: 16px;
  }
  .go.hidden {
    display: none;
  }
  .go {
    position: sticky;
    bottom: calc(var(--tabbar-h) + var(--safe-bottom) + 8px);
    z-index: 5;
    margin-top: 8px;
    padding: 12px;
    border-radius: var(--r-lg);
    background: var(--bar);
    -webkit-backdrop-filter: saturate(180%) blur(20px);
    backdrop-filter: saturate(180%) blur(20px);
    box-shadow: var(--shadow);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  @media (min-width: 768px) {
    .go {
      bottom: 16px;
    }
  }
  .go-row {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) 44px;
    gap: 8px;
  }
  .go-row.two {
    grid-template-columns: auto minmax(0, 1fr);
  }
  .go-row > :global(.btn:nth-child(3)) {
    padding: 0;
  }
  .go-row > :global(.btn) {
    min-width: 0;
    overflow: hidden;
  }
  /* very narrow phones (320 px): without icons and with less padding both buttons fit */
  @media (max-width: 359px) {
    .go-row > :global(.btn:not(:nth-child(3))) {
      padding: 0 10px;
      font-size: 15px;
    }
    .go-row > :global(.btn:not(:nth-child(3)) svg) {
      display: none;
    }
  }
  .status {
    margin: 0;
    min-height: 18px;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    text-align: center;
    font-size: 13px;
    line-height: 1.3;
    color: var(--text-2);
  }
  .status span {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .status .sum {
    color: var(--text);
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }
  .status .bad {
    color: var(--danger);
  }
  .status .warn {
    color: var(--warning, #ff9500);
  }
  /* pre-print check: how many notes, tap scrolls to the card */
  .checkchip {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 2px 8px;
    border: 0;
    border-radius: 999px;
    background: color-mix(in srgb, var(--warning, #ff9500) 18%, transparent);
    color: var(--text);
    font: inherit;
    font-size: 12px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    cursor: pointer;
  }
  .checkchip :global(svg) {
    color: var(--warning, #ff9500);
  }
  .jrow {
    flex: 1;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    min-width: 0;
  }
  .jrow.unused {
    opacity: 0.5;
  }
  .jk {
    flex: none;
    color: var(--text-2);
  }
  .jv {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
    text-align: right;
  }
  .jv small {
    font-size: 13px;
    color: var(--text-2);
  }
  .jv.pool {
    flex-direction: column;
    align-items: flex-end;
    gap: 0;
  }
  .jv.pool > * {
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .jv small.bad {
    color: var(--danger);
  }
  .jv .mtext {
    align-items: flex-end;
  }
  .inline-select {
    border: 0;
    background: transparent;
    color: var(--text);
    font-size: 16px;
    text-align: right;
    text-align-last: right;
    padding: 4px 0;
    min-width: 0;
    max-width: 60%;
  }
  .sw.small {
    width: 16px;
    height: 16px;
  }
  .morebtn {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 12px 16px;
    border: 0;
    border-top: 0.5px solid var(--separator);
    background: transparent;
    color: var(--accent);
    font-size: 16px;
    text-align: left;
  }
  .smart {
    display: flex;
    gap: 6px;
    margin: -4px 0 0;
    font-size: 13px;
    line-height: 1.35;
    color: var(--text-2);
  }
  .smart :global(svg) {
    flex: none;
    margin-top: 1px;
    color: var(--accent);
  }
  .smart .link {
    border: 0;
    padding: 0;
    background: none;
    color: var(--accent);
    font-size: 13px;
    font-weight: 600;
  }
  .moresum {
    flex: 1;
    text-align: right;
    font-size: 13px;
    color: var(--text-2);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .morebtn :global(.flip) {
    transform: rotate(180deg);
  }
  .loading {
    display: grid;
    place-items: center;
    padding: 64px;
  }
  .spin {
    width: 28px;
    height: 28px;
    border-radius: 50%;
    border: 3px solid var(--accent);
    border-right-color: transparent;
    animation: spin 0.8s linear infinite;
  }
  .spin.small {
    width: 18px;
    height: 18px;
    border-width: 2px;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  .sheet-text {
    font-size: 16px;
    color: var(--text-2);
  }
</style>
