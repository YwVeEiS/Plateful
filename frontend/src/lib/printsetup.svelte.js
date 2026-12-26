// The print draft of pages/PrintSetup.svelte: file, printer, mapping, settings, profiles, edit/paint/parts and the
// values derived from them. Create it while the page initialises (its effects belong to the page). The sections in
// components/printsetup/ get it as a prop. Rules are pure functions in printsetup.js; slicing and sending are in
// printsetup-send.js.
import { untrack } from 'svelte';
import { t, i18n } from './i18n.svelte.js';
import { get } from './api.js';
import { go, route } from './router.svelte.js';
import { linkWish } from './wishes.svelte.js';
import { toast } from './ui.svelte.js';
import {
  store,
  startPrinters,
  printerById,
  samePrinter,
  autoMapping,
  usableTools,
  grams,
  endClock,
} from './printers.svelte.js';
import { deviceSlicer } from './nativeapp.js';
import { sliceOnDevice } from './device.js';
import { flowCaliDefault } from './calib.js';
import { precheck } from './precheck.js';
import { colorFor } from './swaps.js';
import { fixedLanes, ownLanes } from './lanes.js';
import { enclosed } from './materials.js';
import { spoolStore, loadSpools } from './spools.svelte.js';
import {
  capsOf,
  bedOf,
  hasStartOptions,
  autoFlowOf,
  printerBusy as busyOf,
  finishedJobName,
  preselectPrinter,
  isSys,
  resetForPrinter,
  basicFrom,
  profileIds,
  profileNames,
  warpType as warpOf,
  smartAdhesion as adhesionOf,
  applyNext,
  validMixes as mixesOf,
  mixNeed,
  shownFilaments,
  fitMapping,
  followShown,
  againProfiles,
  againMapping,
  sliceKey,
  sliceEnded,
} from './printsetup.js';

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

function loadBasic() {
  let raw = null;
  try {
    raw = localStorage.getItem('plateful-basic');
  } catch {
    /* egal */
  }
  return basicFrom(raw);
}

/** Only a warning: the print still starts (printers pause on their own when a spool runs out). */
export function shortText(f) {
  return f.slot
    ? t('print.spool_short', { missing: grams(f.missing), slot: f.slot })
    : t('print.spool_short_any', { missing: grams(f.missing) });
}

export class PrintDraft {
  // --- file, printer, plates ---
  file = $state(null);
  loadError = $state(null);
  printerId = $state(null);
  useCreator = $state(true);
  plate = $state(1);
  morePlates = $state([]); // further plates, sliced in the same run and printed one after another
  group = $state([]); // [{id, plate}] of the last slice job
  mapping = $state([]);
  // --- settings ---
  basic = $state(loadBasic());
  advancedOn = $state(loadFlag('plateful-advanced-on'));
  advanced = $state({}); // only changed Orca values, apply to this print
  plateType = $state(null);
  options = $state({ bed_level: true, flow_cali: false, timelapse: false });
  moreOpen = $state(loadFlag('plateful-more-open')); // "More settings" unfolded
  // --- sheets and flow ---
  printerPick = $state(false);
  actionsOpen = $state(false); // ⋯: queue, only upload
  afterSlice = $state(null); // 'preview': show the layers when the slice is done
  picking = $state(null); // index of the filament whose spool is being chosen
  filSearch = $state('');
  slotFor = $state(null); // slot whose filament is set by hand (SlotFilament)
  sending = $state('');
  plateAsk = $state(null); // action run after "Plate is clear"
  shortAsk = $state(null); // { action, plateConfirmed } run after "Print anyway"
  checksShown = $state(0);
  // --- slice ---
  sliceId = $state(null);
  sliceErr = $state(null);
  sentKey = $state(''); // sliceKey of the last slice
  cost = $state(null);
  swap = $state(true); // different colours on one slot: swap the spool during the print (lib/swaps.js)
  swapPlan = $state(null); // plan of the finished slice (GET /slices/{id}/swaps)
  swapSuggestion = $state(null); // a mapping without conflicts, if the backend found one
  cutting = $state(false);
  // --- 3D view, edit, paint, parts ---
  viewer = $state();
  viewerSettled = $state(false);
  view = $state('model'); // model | layers
  editing = $state(false); // editing in 3D
  editFull = $state(''); // full EditPanel open (its start tab); '' = only the quick bar
  edit = $state(null); // [{src, m}] or null (unchanged)
  extraEdits = $state([]); // many copies: edit per further plate (only applies with edit)
  editInfo = $state({});
  editOutside = $state(false);
  canEdit = $state(false);
  painting = $state(false); // Malen (M5)
  paint = $state.raw(null); // [{key, n, color?, supports?, seam?}] (Uint8Array per triangle, 255 = unchanged, 254 = tree in trees)
  paintVersion = $state(0);
  paintUndo = $state(false);
  canPaint = $state(false);
  reserve = null; // {n, tool}: colour that is added as a new filament on the first stroke
  extraFilaments = $state([]); // painted colours beyond the file's (M5)
  partsKey = $state(''); // parts and height ranges (lib/parts.js), '' = none
  partsMax = 0; // highest filament number in parts
  // mixed colours (Color Mixing): [{a, b, ratio}], baseFil '' or 'm1' … = whole model in this mix
  mixes = $state([]);
  baseFil = $state('');
  // --- profiles ---
  // own profiles (More → Profiles): process instead of quality, filament per model filament (null = matching the spool)
  ownProfiles = $state([]);
  processProfile = $state(null);
  filProfiles = $state([]);
  // Orca's own profiles for the chosen printer; a choice is stored as "sys:<name>", own profiles as their id
  sysProfiles = $state({ processes: [], filaments: [] });
  paTools = $state(null); // {index: profile has a PA} of the chosen printer
  // --- smart settings (lib/detect.js): supports and brim from the shape and the material ---
  smart = $state(null);
  manual = { supports: false, adhesion: false }; // picked by hand for this model
  limits = $state(null); // the printer's own overhang and bridge limits (calibration K3)
  oriented = $state(null); // {turned, overhang, before} after turning
  // --- queue across printers (#/print/<id>?pool=1) ---
  pool = $state(route.query.pool === '1');
  poolTarget = $state();
  enqueuing = $state(false);
  // --- print again (#/print/<id>?from=<slice>) ---
  prefill = $state(null); // pending | ready | null
  prefillParams = null;
  beforeNext = null; // settings before the "Something went wrong" suggestion

  paFor = 0;
  detectTimer = null;
  prevShown = null;
  editPlate = 1;
  chainDone = 0;
  spoolsAsked = false;

  ownFilaments = $derived(this.ownProfiles.filter((x) => x.kind === 'filament'));
  ownProcesses = $derived(this.ownProfiles.filter((x) => x.kind === 'process'));
  processProfileId = $derived(typeof this.processProfile === 'number' ? this.processProfile : null);
  processName = $derived(isSys(this.processProfile) ? this.processProfile.slice(4) : null);
  analysis = $derived(this.file?.analysis ?? {});
  baseFilaments = $derived(this.analysis.filaments?.length ? this.analysis.filaments : [{ color: null, type: null }]);
  filaments = $derived([...this.baseFilaments, ...this.extraFilaments]);
  filProfileIds = $derived(profileIds(this.filProfiles, this.filaments.length));
  filNames = $derived(profileNames(this.filProfiles, this.filaments.length));
  plates = $derived(this.analysis.plates ?? []);
  printer = $derived(this.printerId ? printerById(this.printerId) : null);
  model = $derived(this.printer ? store.catalog?.models?.[this.printer.model] : null);
  caps = $derived(capsOf(this.printer, this.model));
  // build plate of the chosen printer (mm); the 3D view is rebuilt on a change
  bed = $derived(bedOf(this.caps));
  tools = $derived(usableTools(this.printer));
  // slots with a spool the printer doesn't recognise: set their filament by hand (SlotFilament)
  unknownTools = $derived((this.printer?.state?.tools ?? []).filter((x) => !x.empty && !x.type && !x.color));
  // bed levelling and timelapse switches exist for Bambu and the U1; other Klipper printers start plainly
  hasOptions = $derived(hasStartOptions(this.caps));
  // X1 (lidar): measures flow dynamics itself at the start. Always off by default; the hint says when every slot
  // the print uses already has a pressure advance in its profile. P1/A1 have no lidar: no switch, always off.
  autoFlow = $derived(autoFlowOf(this.caps));
  usesPa = $derived(this.autoFlow && !!this.paTools && !flowCaliDefault(this.paTools, this.mapping));
  creatorPossible = $derived(this.file?.ext === '.3mf' && !!this.analysis.creator_settings);
  // settings for another printer (e.g. a P2S project on the U1): take our own by default;
  // "From the file" then only takes the shape settings (backend: catalog.DESIGN_KEYS)
  creatorForeign = $derived(
    this.creatorPossible && !!this.printer && !samePrinter(this.printer.model, this.analysis.creator_printer),
  );
  usesCreator = $derived(this.creatorPossible && this.useCreator);
  slice = $derived(this.sliceId ? store.slices[this.sliceId] : null);
  result = $derived(this.slice?.status === 'done' ? this.slice.result : null);
  used = $derived(this.result?.used_filaments ?? null);
  short = $derived(this.cost?.short ?? []);
  groupSlices = $derived(this.group.length > 1 ? this.group.map((g) => ({ ...g, s: store.slices[g.id] })) : []);
  groupDone = $derived(this.groupSlices.length > 0 && this.groupSlices.every((g) => g.s?.status === 'done'));
  // with several plates only send when all are done
  ready = $derived(!!this.result && !this.stale && (this.group.length < 2 || this.groupDone));
  groupTotal = $derived(
    this.groupDone
      ? {
          seconds: this.groupSlices.reduce((a, g) => a + (g.s.result.seconds || 0), 0),
          grams: this.groupSlices.reduce((a, g) => a + (g.s.result.grams_total || 0), 0),
        }
      : null,
  );
  end = $derived(this.result ? endClock(this.result.seconds, i18n.lang) : null);
  thumbUrl = $derived(
    this.analysis.plates?.find((p) => p.index === this.plate)?.thumbnail
      ? `/api/files/${this.fileId}/plates/${this.plate}.png`
      : '',
  );
  warpType = $derived(warpOf(this.shownIdx.map((i) => this.toolFor(i)?.type || this.filaments[i]?.type)));
  smartAdhesion = $derived(adhesionOf(this.smart, this.warpType));
  smartOff = $derived(this.usesCreator);
  limitsKey = $derived.by(() => {
    const m = this.tools.find((x) => x.index === this.mapping[0])?.type;
    return this.printerId && m ? JSON.stringify([this.printerId, m]) : '';
  });
  // only send mixes of existing filaments
  validMixes = $derived(mixesOf(this.mixes, this.filaments.length));
  shownIdx = $derived(
    shownFilaments({
      count: this.filaments.length,
      baseCount: this.baseFilaments.length,
      plates: this.plates,
      chosen: [this.plate, ...this.morePlates],
      painted: !!this.paint,
      partsKey: this.partsKey,
      partsMax: this.partsMax,
      mixes: this.mixes,
    }),
  );
  // Slicing starts only from the button. wantKey describes the current settings, sentKey the ones of the
  // last slice; if they differ, the result is stale and can't be printed until it's sliced again.
  wantKey = $derived(sliceKey(this));
  canSlice = $derived(
    !!this.file &&
      !!this.printerId &&
      this.mapping.length > 0 &&
      !this.editing &&
      !this.painting &&
      this.prefill !== 'pending' &&
      (!this.snapshotWanted() || this.viewerSettled),
  );
  stale = $derived(!!this.sentKey && this.wantKey !== this.sentKey); // only another of the chosen plates viewed: same key
  slicing = $derived(!!this.sliceId && !!this.slice && !this.stale && !sliceEnded(this.slice.status));
  printerBusy = $derived(busyOf(this.printer));
  printerOffline = $derived(this.printer?.state?.status === 'offline');
  // print in one step: already sliced → send; otherwise slice, the server starts the job afterwards
  primary = $derived(this.printerBusy ? 'queue' : 'print');
  chain = $derived(this.slice?.params?.then ?? null);
  chaining = $derived(
    !!this.chain &&
      this.chain.state === 'waiting' &&
      !['failed', 'cancelled'].includes(this.slice?.status) &&
      !this.sliceErr,
  );
  held = $derived(this.chain?.state === 'held' && !this.stale ? this.chain.reason : null);
  canGo = $derived(this.ready || (this.canSlice && !this.slicing));
  fresh = $derived(!!this.result && !this.stale);
  // for the layer preview: colour, material and slot of each filament as mapped (lib/layerColors.js)
  layerFilaments = $derived(
    this.filaments.map((f, i) => {
      const tl = this.toolFor(i);
      const color = colorFor(i, { plan: this.swap ? this.swapPlan : null, own: f.color, spool: tl?.color });
      return { color, type: tl?.type || f.type || null, slot: tl?.label || null };
    }),
  );
  // pre-print check (lib/precheck.js): the filaments this print uses, with the slot each one comes from
  checkFilaments = $derived(
    this.shownIdx
      .filter((i) => !this.used || this.used.includes(i))
      .map((i) => ({
        i,
        type: (this.pool ? null : this.toolFor(i)?.type) || this.filaments[i]?.type || null,
        tool: this.pool ? null : (this.toolFor(i) ?? null),
      })),
  );
  checks = $derived(
    this.printer
      ? precheck({
          printer: this.pool
            ? null
            : {
                filamentSystem: this.caps.filament_system ?? null,
                enclosed: enclosed(this.printer.model, this.model),
                plates: this.model?.plates ?? [],
                fixedLanes: fixedLanes(this.printer),
              },
          plate: this.pool ? null : this.plateType,
          filaments: this.checkFilaments,
          tools: this.pool ? [] : this.tools,
          smart: this.smart,
          smartOff: this.smartOff,
          basic: this.basic,
          warnings: this.fresh ? (this.result.warnings ?? []) : [],
          short: this.fresh
            ? this.short.map((f) => ({ spool_id: f.spool_id, missing: grams(f.missing), slot: f.slot }))
            : [],
          spools: spoolStore.spools,
          now: Date.now(),
        })
      : [],
  );
  finishedJob = $derived(finishedJobName(this.printer?.state));

  constructor(fileId) {
    this.fileId = fileId;
    // approved wish (family mode, #/print/<id>?wish=<wish>): the job created here is linked to the wish
    this.wishId = Number(route.query.wish) || null;
    // "Print again" from the library (#/print/<id>?from=<slice>): take the settings of that slice
    this.fromSlice = Number(route.query.from) || null;
    // in the app with "Slice on this device": the server prepares, Orca runs here (lib/device.js)
    this.onDevice = !!deviceSlicer();

    startPrinters();
    get('/profiles')
      .then((r) => (this.ownProfiles = r.profiles))
      .catch(() => null);
    if (this.fromSlice) {
      this.prefill = 'pending';
      get(`/slices/${this.fromSlice}`)
        .then((s) => (s.file_id === fileId ? (this.prefillParams = s) : null))
        .catch(() => null)
        .finally(() => (this.prefill = this.prefill === 'pending' ? 'ready' : this.prefill));
    }

    $effect(() => {
      const id = this.printerId;
      this.sysProfiles = { processes: [], filaments: [] };
      if (!id) return;
      get(`/printers/${id}/system-profiles`)
        .then((r) => {
          if (this.printerId === id) this.sysProfiles = r;
        })
        .catch(() => {});
    });
    $effect(() => {
      const id = this.printerId;
      this.paTools = null;
      if (!id || !this.autoFlow) return;
      const my = ++this.paFor;
      get(`/calibrations/pressure-advance?printer_id=${id}`)
        .then((r) => my === this.paFor && (this.paTools = r.tools ?? {}))
        .catch(() => my === this.paFor && (this.paTools = {}));
    });
    $effect(() => {
      for (const s of [this.slice, ...this.groupSlices.map((g) => g.s)]) {
        if (s?.status === 'device') sliceOnDevice(s.id);
      }
    });
    $effect(() => {
      const f = this.creatorForeign;
      if (this.creatorPossible) untrack(() => (this.useCreator = !f));
    });
    // estimated filament cost (spool price from Spoolman, otherwise the default price) and spools running low
    $effect(() => {
      const id = this.result ? this.sliceId : null;
      this.cost = null;
      if (!id) return;
      get(`/slices/${id}/cost`)
        .then((c) => {
          if (this.sliceId === id) this.cost = c;
        })
        .catch(() => {});
    });
    // spool swaps during the print (more colours than slots): the plan of the finished slice
    $effect(() => {
      const id = this.result && this.caps.filament_swap ? this.sliceId : null;
      this.swapPlan = null;
      this.swapSuggestion = null;
      if (!id) return;
      get(`/slices/${id}/swaps`)
        .then((r) => {
          if (this.sliceId !== id) return;
          this.swapPlan = r.plan ?? null;
          this.swapSuggestion = r.suggestion ?? null;
        })
        .catch(() => {});
    });
    // the printer's own overhang and bridge limits for the material of the first slot, else lib/detect.js's
    $effect(() => {
      const key = this.limitsKey;
      this.limits = null;
      if (!key) return;
      const [p, m] = JSON.parse(key);
      get(`/calibrations/limits?printer_id=${p}&material=${encodeURIComponent(m)}`)
        .then((r) => key === this.limitsKey && (this.limits = r.match ?? null))
        .catch(() => {});
    });
    // after moving, rotating or arranging: look again
    $effect(() => {
      this.edit;
      this.extraEdits;
      this.limits;
      if (!this.editing && !this.painting && this.viewerSettled) untrack(() => this.runDetect());
    });
    $effect(() => {
      const s = this.smart;
      const a = this.smartAdhesion;
      if (!s || this.smartOff) return;
      untrack(() => {
        if (!this.manual.supports && this.basic.supports !== s.supports) this.basic.supports = s.supports;
        if (!this.manual.adhesion && this.basic.adhesion !== a) this.basic.adhesion = a;
      });
    });
    $effect(() => {
      this.viewer?.showOverhangs(!this.painting && !this.smartOff);
    });
    // load the file
    $effect(() => {
      get(`/files/${fileId}`)
        .then((f) => {
          this.file = f;
          this.plate = f.analysis?.plates?.[0]?.index ?? 1;
        })
        .catch((e) => (this.loadError = e));
    });
    $effect(() => {
      if (this.prefill !== 'ready' || !this.file || !store.printers.length) return;
      this.prefill = null;
      if (this.prefillParams) this.applyPrefill(this.prefillParams);
    });
    // preselect a printer: the last used one, otherwise a free one, otherwise the first
    $effect(() => {
      if (this.printerId || !store.printers.length || this.prefill) return;
      let last = null;
      try {
        last = Number(localStorage.getItem('plateful-printer'));
      } catch {
        /* egal */
      }
      this.choosePrinter(preselectPrinter(store.printers, last).id);
    });
    // tools change (spool swapped) or the file arrives: map again if the mapping no longer fits
    $effect(() => {
      if (!this.file || !this.printer) return;
      const m = fitMapping(this.mapping, this.filaments.length, this.tools, () => this.autoMap());
      if (m !== this.mapping) this.mapping = m;
    });
    $effect(() => {
      const s = this.shownIdx;
      if (this.mapping.length !== this.filaments.length) return;
      const m = followShown(
        this.mapping,
        s,
        this.prevShown,
        () => usableTools(this.printer),
        (i, free) => autoMapping([this.filaments[i]], { state: { tools: free } }, true)[0],
      );
      this.prevShown = s;
      if (m !== this.mapping) this.mapping = m;
    });
    // another plate: the edit no longer applies
    $effect(() => {
      if (this.plate !== this.editPlate) {
        this.editPlate = this.plate;
        this.edit = null;
        this.extraEdits = [];
        this.editing = false;
        this.editOutside = false;
        this.canEdit = false;
        this.paint = null;
        this.painting = false;
        this.canPaint = false;
        this.extraFilaments = [];
        this.partsKey = '';
        this.partsMax = 0;
      }
    });
    // settings changed after slicing: the old layers no longer apply, back to the model
    $effect(() => {
      if (this.stale && this.view === 'layers') this.view = 'model';
    });
    $effect(() => {
      if (this.afterSlice === 'preview' && this.result && !this.stale) {
        this.afterSlice = null;
        this.view = 'layers';
      }
    });
    // the server started it: back to the printers
    $effect(() => {
      const chain = this.chain;
      if (chain?.state !== 'started' || this.chainDone === this.sliceId) return;
      this.chainDone = this.sliceId;
      linkWish(this.wishId, chain.jobs?.[0]);
      const n = chain.jobs?.length ?? 1;
      const key = { print: 'print.started', queue: 'print.queued', upload: 'print.uploaded' }[chain.action];
      const warn = chain.short?.length ? chain.short.map(shortText).join(' ') : '';
      const name = this.printer?.name ?? '';
      if (warn) toast(t('print.started_short', { warn }), { kind: 'error', ms: 7000 });
      else toast(n > 1 ? t('print.plates_sent', { n, name }) : t(key, { name }));
      go('/');
    });
    // how long a spool has been open comes from Spoolman: only load it when a slot names its spool
    $effect(() => {
      if (this.spoolsAsked || spoolStore.loaded || !this.checkFilaments.some((f) => f.tool?.spool_id)) return;
      this.spoolsAsked = true;
      loadSpools();
    });
  }

  // --- printer and mapping ---

  toolFor = (i) => (this.printer?.state?.tools ?? []).find((x) => x.index === this.mapping[i]);
  // colour of filament i as printed: a colour swapped in during the print keeps its own (lib/swaps.js)
  colorFor = (i) =>
    colorFor(i, {
      plan: this.swap ? this.swapPlan : null,
      own: this.filaments[i]?.color,
      spool: this.toolFor(i)?.color,
    });

  autoMap() {
    return autoMapping(this.filaments, this.printer, this.shownIdx.length > 1);
  }

  choosePrinter = (id) => {
    this.printerId = id;
    try {
      localStorage.setItem('plateful-printer', String(id));
    } catch {
      /* egal */
    }
    const p = printerById(id);
    const r = resetForPrinter(this, p, store.catalog?.models?.[p?.model]);
    this.plateType = r.plateType;
    this.options.bed_level = r.bed_level;
    this.options.flow_cali = r.flow_cali;
    if (r.processProfile !== this.processProfile) this.processProfile = r.processProfile;
    if (r.filProfiles !== this.filProfiles) this.filProfiles = r.filProfiles;
    this.remap();
  };

  remap() {
    if (!this.file) return;
    this.mapping = this.autoMap();
  }

  setTool = (i, idx) => {
    this.mapping[i] = idx;
    this.picking = null;
  };

  setFilProfile = (i, id) => {
    const next = [...this.filProfiles];
    next[i] = id;
    this.filProfiles = next;
    this.picking = null;
    this.filSearch = '';
  };

  profileName = (id) => {
    if (isSys(id)) return id.slice(4);
    return this.ownProfiles.find((x) => x.id === id)?.name ?? '';
  };

  mixColor = (n) => this.toolFor(n - 1)?.color || this.filaments[n - 1]?.color || null;

  // --- settings ---

  toggleAdvanced = (on) => saveFlag('plateful-advanced-on', on);

  toggleMore = () => {
    this.moreOpen = !this.moreOpen;
    saveFlag('plateful-more-open', this.moreOpen);
  };

  applySmart = () => {
    this.manual = { supports: false, adhesion: false };
    this.basic.supports = this.smart.supports;
    this.basic.adhesion = this.smartAdhesion;
  };

  // "Something went wrong" help: its suggestion for the next print of this model, can be undone
  takeNext = (n) => {
    const { basic, advanced, advancedOn, manual } = this;
    this.beforeNext = { basic: { ...basic }, advanced: { ...advanced }, advancedOn, manual: { ...manual } };
    const r = applyNext(this, n);
    this.basic = r.basic;
    this.manual = r.manual;
    if (r.advanced !== this.advanced) {
      this.advanced = r.advanced;
      this.advancedOn = r.advancedOn;
    }
  };

  undoNext = () => {
    if (!this.beforeNext) return;
    ({
      basic: this.basic,
      advanced: this.advanced,
      advancedOn: this.advancedOn,
      manual: this.manual,
    } = this.beforeNext);
    this.beforeNext = null;
  };

  fixCheck = (fix) => {
    if (fix.plate) this.plateType = fix.plate;
    else if (fix.lanes) this.mapping = ownLanes(this.mapping, this.tools);
    else if (fix.tool != null) this.mapping[fix.filament] = fix.tool;
    else if (fix.basic) {
      for (const [k, v] of Object.entries(fix.basic)) {
        this.basic[k] = v;
        if (k in this.manual) this.manual[k] = true;
      }
    }
  };

  applyPrefill(s) {
    const p = s.params || {};
    const pr = store.printers.find((x) => x.id === s.printer_id);
    if (pr) this.choosePrinter(pr.id);
    if (this.plates.some((x) => x.index === p.plate)) this.plate = p.plate;
    if (p.basic) {
      this.basic = { ...this.basic, ...p.basic };
      this.manual = { supports: true, adhesion: true };
    }
    const prof = againProfiles(p, this.processProfile, this.filProfiles);
    if (prof.processProfile !== this.processProfile) this.processProfile = prof.processProfile;
    if (prof.filProfiles !== this.filProfiles) this.filProfiles = prof.filProfiles;
    if (p.advanced && Object.keys(p.advanced).length) {
      this.advanced = { ...p.advanced };
      this.advancedOn = true;
    }
    if (p.plate_type && (!pr || store.catalog?.models?.[pr.model]?.plates?.includes(p.plate_type)))
      this.plateType = p.plate_type;
    if (typeof p.use_creator === 'boolean' && this.creatorPossible) this.useCreator = p.use_creator;
    if (pr) {
      const valid = new Set(usableTools(pr).map((x) => x.index));
      const m = againMapping(p.mapping, this.baseFilaments.length, valid, route.query.slots);
      if (m) this.mapping = m;
    }
    toast(t(p.edit || p.painted ? 'library.again_lost' : 'library.again_hint'), { ms: 3500 });
  }

  // --- plates ---

  togglePlate = (idx) => {
    if (idx === this.plate) {
      if (!this.morePlates.length) return;
      this.plate = this.morePlates[0];
      this.morePlates = this.morePlates.slice(1);
    } else if (this.morePlates.includes(idx)) {
      this.morePlates = this.morePlates.filter((x) => x !== idx);
    } else {
      this.morePlates = [...this.morePlates, idx].sort((a, b) => a - b);
      this.edit = null;
      this.extraEdits = [];
      this.paint = null;
      this.painting = false;
      this.extraFilaments = [];
    }
  };

  showPlate = (idx) => {
    if (this.morePlates.includes(idx)) {
      // same choice, only viewing another plate: show the existing result, don't slice again
      this.morePlates = [...this.morePlates.filter((x) => x !== idx), this.plate].sort((a, b) => a - b);
      const g = this.group.find((x) => x.plate === idx);
      if (g) this.sliceId = g.id;
    }
    this.plate = idx;
  };

  // viewer: take an image first, then slice (for the preview image on the printer)
  snapshotWanted() {
    return this.file && (this.file.ext !== '.3mf' || !this.thumbUrl || !!this.edit);
  }

  // --- 3D view: smart settings, orientation ---

  runDetect() {
    clearTimeout(this.detectTimer);
    this.detectTimer = setTimeout(async () => {
      if (!this.viewer || this.editing || this.painting) return;
      try {
        this.smart = await this.viewer.detect(this.limits);
      } catch (e) {
        console.warn('detect', e);
        this.smart = null;
      }
    }, 250);
  }

  // STL/OBJ: lay each object on the face with the fewest overhangs that stands safely (only when clearly better),
  // sliced exactly as shown. 3MF only by the button (makers have mostly oriented it already).
  async autoOrient() {
    if (this.file?.ext === '.3mf' || this.edit || this.fromSlice) return;
    try {
      const r = await this.viewer?.orientBest({ all: true, strict: true, limits: this.limits });
      this.oriented = r?.turned ? r : null;
    } catch (e) {
      console.warn('orient', e);
    }
  }

  undoOrient = () => {
    this.oriented = null;
    this.viewer?.act('reset');
  };

  viewerReady = () => {
    this.canEdit = !!this.viewer?.canEdit();
    this.canPaint = !!this.viewer?.canPaint();
    setTimeout(() => (this.viewerSettled = true), 50);
    setTimeout(async () => {
      await this.autoOrient();
      this.runDetect();
    }, 60);
  };

  // --- paint, parts, edit ---

  // painting: filament number for a tool (add a new colour only on the first stroke)
  colorOf = (idx) => {
    const i = this.mapping.indexOf(idx);
    if (i >= 0) return i + 1;
    const n = this.filaments.length + 1;
    if (n > 16) return null;
    this.reserve = { n, tool: idx };
    return n;
  };

  onPaint = (e) => {
    this.paint = e.paint?.length ? e.paint : null;
    this.paintVersion = e.version;
    this.paintUndo = e.canUndo;
    const reserve = this.reserve;
    if (reserve && e.colors >= reserve.n && this.filaments.length + 1 === reserve.n) {
      const tl = this.tools.find((x) => x.index === reserve.tool);
      this.extraFilaments = [...this.extraFilaments, { color: tl?.color ?? null, type: tl?.type ?? null }];
      this.mapping = [...this.mapping, reserve.tool];
      this.reserve = null;
    }
  };

  startPainting = () => {
    this.view = 'model';
    this.painting = true;
  };

  stopPainting = () => {
    this.painting = false;
    // remove new colours that are no longer used at the end
    const used = this.viewer?.paintAct('usedColors') ?? 1;
    this.dropExtra(Math.max(used, this.partsMax));
    this.reserve = null;
  };

  // keep painted/part filaments up to number n, remove the rest
  dropExtra(n) {
    const base = this.baseFilaments.length;
    const keep = Math.max(0, n - base);
    if (this.extraFilaments.length > keep) {
      this.extraFilaments = this.extraFilaments.slice(0, keep);
      this.mapping = this.mapping.slice(0, base + keep);
    }
  }

  // parts in further filaments: add filaments up to that number (the printer's tools in order)
  growFor = (n) => {
    while (this.filaments.length < Math.min(n, 16)) {
      const tl = this.tools[this.filaments.length] ?? this.tools[this.tools.length - 1];
      this.extraFilaments = [...this.extraFilaments, { color: tl?.color ?? null, type: tl?.type ?? null }];
      this.mapping = [...this.mapping, tl?.index ?? 0];
    }
  };

  startEditing = () => {
    this.editFull = 'rotate';
    this.editing = true;
  };

  onEdit = (e) => {
    if ('parts' in e) {
      this.partsKey = e.parts;
      const before = this.partsMax;
      this.partsMax = e.partsMax || 0;
      this.growFor(this.partsMax);
      // fewer filaments in parts and nothing painted: remove the extra ones again
      if (this.partsMax < before && !this.paint) this.dropExtra(Math.max(this.partsMax, mixNeed(this.mixes)));
    }
    if ('edit' in e) this.edit = e.edit;
    if ('extra' in e) this.extraEdits = e.extra;
    if (!this.edit) this.extraEdits = [];
    if ('outside' in e) this.editOutside = e.outside;
    if (e.info) this.editInfo = e.info;
  };
}
