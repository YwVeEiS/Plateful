// Answers for every /api/* call of the layout test. All names are long and without spaces,
// so nothing can wrap at a space: the layout has to cut or break them itself.
export const LONG = 'Sehr_langer_Dateiname_ohne_Leerzeichen_'.repeat(4).slice(0, 120);
const SHORT_LONG = LONG.slice(0, 60); // printer and token names are limited to 60 characters

const now = '2026-12-10 10:00:00';
const user = {
  id: 1,
  username: SHORT_LONG,
  display_name: SHORT_LONG,
  role: 'admin',
  is_admin: true,
  settings: { language: 'de', theme: 'light', accent: '', advanced: true },
};
const app = {
  instance_name: SHORT_LONG,
  default_language: 'de',
  accent: 'blue',
  spoolman_url: 'http://spoolman.invalid',
  price_per_kg: 20,
  price_per_kwh: 0.35,
  currency: 'EUR',
  detect_url: '',
  detect_base: '',
  detect_token_set: false,
};

// capabilities as the backend delivers them (printers/base.py CAPABILITIES, manager.capabilities_for), for the
// catalog models and the printers
export const CAPS = {
  snapmaker_u1: {
    bed_size: [270, 270],
    gcode_flavor: 'klipper',
    auto_flow_dynamics: false,
    tool_offset: true,
    bed_mesh: true,
    can_remap: true,
    bed_level_option: true,
    timelapse_option: true,
    timelapse_default: true,
    manual_lanes: false,
    filament_system: 'toolchanger',
    spool_link: true,
    plateful_books_usage: false,
    rfid_vendor: null,
    skip_objects: 'defined',
  },
  bambu_p1s: {
    bed_size: [256, 256],
    gcode_flavor: 'bambu',
    auto_flow_dynamics: false,
    tool_offset: false,
    bed_mesh: false,
    can_remap: true,
    bed_level_option: true,
    timelapse_option: true,
    timelapse_default: false,
    manual_lanes: false,
    filament_system: 'ams',
    spool_link: false,
    plateful_books_usage: true,
    rfid_vendor: 'Bambu Lab',
    skip_objects: 'ids',
  },
};
CAPS.bambu_x1c = { ...CAPS.bambu_p1s, auto_flow_dynamics: true };

const catalog = {
  models: {
    snapmaker_u1: {
      label: 'Snapmaker U1',
      machine: 'Snapmaker U1 (0.4 nozzle)',
      protocol: 'moonraker',
      plates: ['textured', 'smooth'],
      default_plate: 'textured',
      tools: 4,
      vendor: 'Snapmaker',
      nozzle: '0.4',
      capabilities: CAPS.snapmaker_u1,
    },
    bambu_p1s: {
      label: 'Bambu Lab P1S',
      machine: 'Bambu Lab P1S 0.4 nozzle',
      protocol: 'bambu',
      plates: ['textured', 'smooth'],
      default_plate: 'textured',
      tools: 4,
      vendor: 'Bambu Lab',
      nozzle: '0.4',
      capabilities: CAPS.bambu_p1s,
    },
  },
};

const tool = (index, color) => ({
  index,
  label: String(index + 1),
  type: 'PLA',
  sub_type: LONG,
  vendor: LONG,
  color,
  loaded: true,
  empty: false,
  remain: 80,
  bambu_id: null,
  spool_id: index === 0 ? 1 : null,
});

function printer(id, status) {
  return {
    id,
    name: SHORT_LONG,
    model: id === 1 ? 'snapmaker_u1' : 'bambu_p1s',
    protocol: id === 1 ? 'moonraker' : 'bambu',
    host: 'printer.invalid',
    serial: null,
    has_access_code: false,
    settings: {},
    plate_clear: true,
    power_w_default: 120,
    capabilities: CAPS[id === 1 ? 'snapmaker_u1' : 'bambu_p1s'],
    cameras: id === 1 ? [{ id: 'main', name: LONG }] : [], // printer 1: camera, so its page shows the failure detection
    state: {
      status,
      stage: null,
      progress: status === 'printing' ? 0.42 : null,
      remaining: status === 'printing' ? 5400 : null,
      elapsed: status === 'printing' ? 3600 : null,
      layer: 12,
      layers: 240,
      job_file: `${LONG}.gcode`,
      job_name: LONG,
      // the U1 (toolchanger): four nozzles, tool 2 in use and the idle ones warm, so the card has to pick one
      temps: {
        nozzle:
          id === 1
            ? [
                { cur: 150, target: 0 },
                { cur: 215, target: 215 },
                { cur: 170, target: 170 },
                { cur: 25, target: 0 },
              ]
            : [{ cur: 215, target: 215 }],
        bed: { cur: 60, target: 60 },
      },
      tools: [tool(0, '#FF3B30'), tool(1, '#34C759'), tool(2, '#007AFF'), tool(3, '#FFFFFF')],
      error: status === 'error' ? LONG : null,
      message: status === 'error' ? LONG : null,
      updated: 1,
      light: true,
      speed: 2,
      fans: { part: 1 },
      active_tool: id === 1 ? 1 : 0,
      skipped_objects: [],
      current_object: null,
      nozzle: null,
    },
  };
}

// controls of the printer page (base.py CAPABILITIES, set in the Bambu and Moonraker adapters)
const CONTROLS = {
  temp_control: true,
  fan_control: 'always',
  speed_levels: 4,
  jog: true,
  filament_load: true,
  timelapses: true,
  experimental: null,
};
const KLIPPER_CONTROLS = { ...CONTROLS, gcode_console: 'log', macros: true, filament_unload: 'slot' };
const BAMBU_CONTROLS = { ...CONTROLS, gcode_console: 'send', macros: false, filament_unload: 'current' };
Object.assign(CAPS.snapmaker_u1, KLIPPER_CONTROLS);
Object.assign(CAPS.bambu_p1s, BAMBU_CONTROLS);
Object.assign(CAPS.bambu_x1c, BAMBU_CONTROLS);
// a Klipper printer without a filament changer Klipper reports (lanes can be set by hand)
CAPS.klipper = {
  ...CAPS.snapmaker_u1,
  bed_size: null,
  tool_offset: false,
  can_remap: false,
  bed_level_option: false,
  timelapse_option: false,
  manual_lanes: true,
  filament_system: null,
};

function refilled(p, now) {
  const r = { from: '4', to: '3' };
  Object.assign(p.state, { refills: [r] }, now ? { stage: 'refilling', refill: r } : {});
  return p;
}

const job = (id, status, position = 0) => ({
  id,
  slice_id: id,
  printer_id: 1,
  user_id: 1,
  name: LONG,
  status,
  mapping: [0],
  options: {},
  remote_file: null,
  error: status === 'failed' ? { code: LONG } : null,
  position,
  created_at: now,
  started_at: now,
  finished_at: null,
});

const analysis = (plates) => ({
  v: 2,
  type: '3mf',
  creator_settings: false,
  creator_printer: null,
  size_mm: [20, 20, 20],
  filaments: [
    { color: '#FF3B30', type: 'PLA' },
    { color: '#007AFF', type: 'PLA' },
  ],
  plates: Array.from({ length: plates }, (_, i) => ({
    index: i + 1,
    name: `${LONG}_${i + 1}`,
    objects: [{ id: String(i), name: LONG }],
  })),
});

// file 1 is an STL with several plates (so the plate bar shows and the 3D view gets a real model)
const file = (id) => ({
  id,
  name: `${LONG}_${id}${id === 1 ? '.stl' : '.3mf'}`,
  ext: id === 1 ? '.stl' : '.3mf',
  size: 123456,
  analysis: analysis(id === 1 ? 8 : 1),
  created_at: now,
  last_printed: now,
  prints: 3,
  again_slice: id,
});

const historyItem = (id, status) => ({
  id,
  name: LONG,
  status,
  printer_id: 1,
  printer: SHORT_LONG,
  user: SHORT_LONG,
  started_at: now,
  finished_at: now,
  seconds: 3600,
  planned_seconds: 3600,
  file_id: 1,
  slice_id: id,
  grams: 12.3,
  cost: 0.25,
  energy_kwh: 0.12,
  energy_cost: 0.04,
  cost_total: 0.29,
  power_w: 120,
  estimated: false,
  filaments: [{ material: 'PLA', color: '#FF3B30', grams: 12.3, cost: 0.25, spool_id: 1 }],
  error: status === 'failed' ? { code: LONG } : null,
  thumbnail: null,
  rating: status === 'done' ? 'bad' : null,
});

const spool = (id) => ({
  id,
  name: LONG,
  vendor: LONG,
  material: 'PLA',
  color: '#FF3B30',
  colors: [],
  initial_weight: 1000,
  remaining_weight: 400,
  used_weight: 600,
  percent: 40,
  price: 20,
  price_own: false,
  location: LONG,
  comment: LONG,
  archived: false,
  first_used: now,
  last_used: now,
  registered: now,
  chip: false,
  auto: false,
  needs_check: false,
});

// frame 640 × 480 (as an inline picture, the test answers only /api/*), one box of the ML API
const frame = `data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="640" height="480"><rect width="640" height="480" fill="#333"/></svg>')}`;
const detection = (id, feedback) => ({
  id,
  printer_id: 1,
  job_id: 1,
  score: 0.93,
  boxes: [{ conf: 0.9, box: [320, 240, 200, 120] }],
  action: 'pause',
  feedback,
  created_at: now,
  image_url: frame,
});

const profile = (id, kind) => ({
  id,
  kind,
  name: LONG,
  inherits: LONG,
  owner: SHORT_LONG,
  editable: true,
  values: 12,
  material: 'PLA',
  updated_at: now,
});

// guided calibration (feature 3): 1 = flow test to evaluate (field picked), 2 = PA tower with many bands,
// 3 = applied, 4 = sliced (layer preview and print button), 5 = max volumetric speed with a band picked (K1),
// 6 = fit test with a hole picked, 8 = fit saved (K2), 10 = overhang test with fin and bridge picked (70°, kept
// as 65°), 11 = overhang test with only a fin, 12 = limits saved (K3), 7 = shrinkage measured (K2)
const flowFields = Array.from({ length: 9 }, (_, i) => ({
  n: i + 1,
  id: i + 1,
  name: `${LONG}_${i}`,
  offset: (i - 4) * 0.01,
  box: [40 + (i % 3) * 35, 160 - Math.floor(i / 3) * 35, 70 + (i % 3) * 35, 190 - Math.floor(i / 3) * 35],
}));
const calibValues = {
  filament_flow_ratio: 0.98,
  pressure_advance: 0.04,
  enable_pressure_advance: true,
  nozzle_temperature: 215,
  nozzle_temperature_initial_layer: 220,
  filament_retraction_length: 0.8,
  filament_retraction_speed: 30,
  filament_max_volumetric_speed: 21,
  filament_shrink: 100,
  filament_shrinkage_compensation_z: 100,
};
const calibration = (id, kind, status, extra = {}) => ({
  id,
  printer_id: 1,
  tool: 0,
  kind,
  material: 'PLA',
  params: {},
  flavor: 'klipper',
  experimental: false,
  layout:
    kind === 'flow'
      ? { fields: flowFields, bed_box: [40, 55, 140, 190] }
      : kind === 'fit'
        ? {
            bar: [57.94, 14.4],
            pin: 6,
            holes: [
              [5.46, 6, 0],
              [14.39, 6.1, 0.05],
              [23.49, 6.2, 0.1],
              [32.77, 6.4, 0.2],
              [42.28, 6.6, 0.3],
              [52.01, 6.8, 0.4],
            ].map(([x, af, c], i) => ({ n: i + 1, clearance: c, x, y: 9.5, af })),
          }
        : kind === 'overhang'
          ? {
              max_angle: 65,
              size: [157.42, 42],
              fins: [30, 35, 40, 45, 50, 55, 60, 65, 70].map((a, i) => ({
                n: i + 1,
                angle: a,
                base: 5,
                height: 8,
                box: [0, 0, 1, 1],
              })),
              bridges: [10, 20, 30, 40, 50].map((l, i) => ({
                n: i + 1,
                length: l,
                pillar: 4,
                height: 6,
                deck: 1.2,
                box: [0, 0, 1, 1],
              })),
            }
          : kind === 'shrink'
            ? { measure: { x: 100, y: 100, z: 10 }, arm: 10 }
            : {
                bands: Array.from({ length: 41 }, (_, i) => ({
                  n: i + 1,
                  z0: i,
                  z1: i + 1,
                  value: Math.round(i * 0.002 * 1000) / 1000,
                })),
                height: 41,
                size: [70, 70],
              },
  base: { ref: 'sys:Generic PLA', name: LONG, own: false, values: calibValues },
  file_id: 9,
  slice_id: id === 4 ? 77 : null,
  job_id: null,
  status,
  choice: null,
  value: null,
  profile_id: null,
  result: null,
  applied: null,
  created_at: now,
  updated_at: now,
  ...extra,
});
const calibTests = (kind, minutes, grams) => ({
  kind,
  available: true,
  minutes,
  grams,
  experimental: kind === 'pa',
  optional: kind === 'retract_speed',
  params:
    kind === 'temp'
      ? { start: 230, end: 190, step: 5 }
      : kind === 'pa'
        ? { start: 0, end: 0.1, step: 0.002 }
        : kind === 'mvs'
          ? { start: 10, end: 30, step: 0.5 }
          : kind === 'retract'
            ? { start: 0, end: 2, step: 0.1 }
            : kind === 'retract_speed'
              ? { start: 10, end: 30, step: 2 }
              : {},
});

// path without /api and without query → answer
// family mode: wish accounts and their wishes
export const requesterState = {
  setup_needed: false,
  app,
  version: 'test',
  local: false,
  user: { ...user, id: 2, role: 'requester', is_admin: false, is_requester: true },
};
const wish = (id, status) => ({
  id,
  user_id: 2,
  file_id: 1,
  name: `${LONG}.stl`,
  from: SHORT_LONG,
  copies: 12,
  note: LONG,
  status,
  colors: Array.from({ length: 8 }, (_, i) => ({
    color: ['#FF3B30', '#34C759', '#007AFF', '#FFCC00'][i % 4],
    material: LONG.slice(0, 20),
  })),
  decision_note: status === 'declined' ? LONG : '',
  created_at: now,
  decided_at: null,
  updated_at: now,
  progress: status === 'printing' ? 0.42 : null,
  job_id: null,
  order_id: null,
});

// queue across printers: one order per status, long names, many colours
const order = (id, status, extra = {}) => ({
  id,
  user_id: 1,
  file_id: 1,
  name: LONG,
  status,
  printer_id: ['waiting'].includes(status) ? null : 1,
  slice_id: null,
  job_id: null,
  position: id,
  reason: null,
  color_mode: 'similar',
  allowed: [],
  skipped: [],
  plate: 1,
  wants: Array.from({ length: 6 }, (_, i) => ({
    type: `${LONG.slice(0, 16)}${i}`,
    color: ['#FF3B30', '#34C759', '#007AFF'][i % 3],
  })),
  created_at: now,
  updated_at: now,
  ...extra,
});

const answers = {
  '/orders': {
    orders: [
      order(1, 'waiting', { fits: [1, 2, 3], missing: null }),
      order(2, 'waiting', {
        fits: [],
        missing: { type: LONG.slice(0, 20), color: '#FF3B30' },
        why: ['filament_missing'],
      }),
      order(3, 'waiting', { fits: [], missing: null, why: ['bed_small', 'nozzle_soft', 'skipped'] }),
      order(4, 'slicing'),
      order(5, 'ready'),
      order(6, 'ready', { reason: 'nozzle_too_soft' }),
      order(7, 'printing'),
      order(8, 'failed', { reason: LONG }),
      order(9, 'done'),
      order(10, 'cancelled'),
    ],
  },
  '/orders/summary': { waiting: 3, ready: 2 },
  '/auth/state': { setup_needed: false, user, app, version: 'test', local: false },
  '/wishes': {
    wishes: [wish(1, 'open'), wish(2, 'printing'), wish(3, 'approved'), wish(4, 'declined'), wish(5, 'done')],
  },
  '/wishes/summary': { open: 12, requesters: 1, total: 5 },
  '/wishes/1': wish(1, 'open'),
  '/catalog/colors': {
    colors: Array.from({ length: 12 }, (_, i) => ({
      color: ['#FF3B30', '#34C759', '#007AFF', '#FFCC00'][i % 4],
      material: `${LONG.slice(0, 18)}${i}`,
    })),
  },
  '/catalog': catalog,
  '/catalog/machines': { machines: [{ id: 'snapmaker_u1', label: LONG, vendor: LONG }] },
  // printer 1: the U1 refills slot 4 from slot 3 by itself right now (info box instead of a pause)
  '/printers': { printers: [refilled(printer(1, 'printing'), true), printer(2, 'error'), printer(3, 'idle')] },
  '/printers/1': refilled(printer(1, 'printing'), true),
  '/printers/1/macros': { macros: [{ name: LONG }] },
  '/printers/1/timelapses': { timelapses: [{ name: `${LONG}.mp4`, size: 1e6, modified: 1, thumb: null }] },
  '/timelapses': {
    timelapses: [1, 2].map((id) => ({
      id,
      printer_id: 1,
      printer_name: LONG,
      job_id: id,
      name: id === 1 ? LONG : '',
      remote_name: `${LONG}.mp4`,
      size: 2e7,
      seconds: 3725,
      favorite: id === 1,
      recorded_at: '2026-12-01 10:00:00',
      created_at: '2026-12-01 11:00:00',
      video_url: `/api/timelapses/${id}/video`,
      thumb_url: null,
    })),
    printers: [
      { id: 1, name: LONG },
      { id: 2, name: LONG },
    ],
    keep_days: 90,
    max_gb: 20,
  },
  '/printers/1/objects': { objects: [{ id: '1', name: LONG }] },
  '/jobs': { jobs: [job(1, 'printing'), job(2, 'queued', 1), job(3, 'queued', 2), job(4, 'failed')] },
  '/files': { files: [file(1), file(2), file(3)] },
  '/files/1': file(1),
  '/history': {
    items: [historyItem(1, 'done'), historyItem(2, 'failed'), historyItem(3, 'cancelled')],
    more: false,
    currency: 'EUR',
  },
  '/stats': {
    days: 30,
    currency: 'EUR',
    estimated: false,
    price_per_kwh: 0.35,
    totals: {
      prints: 3,
      done: 1,
      failed: 1,
      cancelled: 1,
      seconds: 10800,
      grams: 36.9,
      cost: 0.75,
      energy_kwh: 0.36,
      energy_cost: 0.13,
      cost_total: 0.88,
      success_rate: 0.5,
    },
    printers: [
      {
        printer_id: 1,
        name: SHORT_LONG,
        prints: 3,
        done: 1,
        failed: 1,
        seconds: 10800,
        grams: 36.9,
        cost: 0.75,
        energy_kwh: 0.36,
        energy_cost: 0.13,
        cost_total: 0.88,
        cost_avg: 0.29,
        success_rate: 0.5,
        power_w: 120,
      },
    ],
    materials: [{ material: LONG, grams: 36.9, cost: 0.75, colors: [{ color: '#FF3B30', grams: 36.9 }] }],
    months: [
      {
        month: '2026-11',
        prints: 2,
        grams: 20,
        cost: 0.4,
        seconds: 7200,
        energy_kwh: 0.24,
        energy_cost: 0.08,
        cost_total: 0.48,
      },
      {
        month: '2026-12',
        prints: 3,
        grams: 36.9,
        cost: 0.75,
        seconds: 10800,
        energy_kwh: 0.36,
        energy_cost: 0.13,
        cost_total: 0.88,
      },
    ],
    top: [{ name: LONG, prints: 3, file_id: 1 }],
  },
  '/spools': { configured: true, spools: [spool(1), spool(2)], currency: 'EUR' },
  '/profiles': { profiles: [profile(1, 'filament'), profile(2, 'process')] },
  '/tokens': { tokens: [{ id: 1, name: SHORT_LONG, prefix: 'plt_abcd', created_at: now, last_used: now }] },
  '/admin/users': [
    {
      id: 1,
      username: SHORT_LONG,
      display_name: SHORT_LONG,
      role: 'admin',
      disabled: false,
      created_at: now,
      last_login: now,
    },
    {
      id: 2,
      username: LONG.slice(0, 40),
      display_name: '',
      role: 'user',
      disabled: true,
      created_at: now,
      last_login: null,
    },
  ],
  '/admin/invites': [{ code: 'x'.repeat(40), role: 'user', created_at: now, expires_at: now, used_by: null }],
  '/admin/settings': app,
  '/samples': { models: [{ id: LONG, name: LONG, size: 1000 }] },
  '/import/accounts': { makerworld: { connected: true, updated_at: now } },
  '/push/status': { enabled: false, supported: false, subscriptions: 0 },
  '/push/key': { key: '' },
  '/me/profile': user,
  '/profiles/1': {
    ...profile(1, 'filament'),
    base: LONG,
    fallback: true,
    model: 'snapmaker_u1',
    models: [{ id: 'snapmaker_u1', label: LONG }],
    fields: [],
    defaults: {},
    set: {},
    other: [LONG, LONG],
  },
  '/printers/1/cameras': { cameras: [{ name: LONG, url: `http://camera.invalid/${LONG}`, kind: 'mjpeg' }] },
  '/printers/1/nozzle': { reported: null, profile: null, suggest: null },
  // failure detection: a hit without feedback (banner on the printer page) and the list of hits
  '/printers/1/detect': {
    on: true,
    action: 'pause',
    sensitivity: 'normal',
    active: true,
    level: 'bad',
    score: 0.93,
    frames: 12,
    checked: 1,
    error: null,
    paused: true,
    relaxed: 1,
    configured: true,
    hit: detection(1, null),
  },
  '/printers/1/detections': { detections: [detection(1, null), detection(2, 'false'), detection(3, 'real')] },
  '/import/search': {
    total: 2,
    more: false,
    items: [1, 2].map((id) => ({
      id: String(id),
      url: `https://example.invalid/${id}`,
      title: LONG,
      author: LONG,
      cover: null,
      likes: 1234,
      downloads: 98765,
    })),
  },
  '/calibrations/tests': {
    printer: { id: 1, name: SHORT_LONG, model: 'snapmaker_u1', flavor: 'klipper', bambu: false, bowden: false },
    tool: { index: 0, label: 'T1', type: 'PLA', color: '#FF3B30', empty: false },
    material: 'PLA',
    profile: { name: LONG, own: false },
    values: calibValues,
    tests: [
      calibTests('temp', 55, 17),
      calibTests('flow', 30, 15),
      calibTests('pa', 20, 12),
      calibTests('retract', 12, 1),
      calibTests('retract_speed', 8, 1),
      calibTests('mvs', 15, 7),
      calibTests('overhang', 30, 8),
      calibTests('fit', 15, 3),
      { ...calibTests('shrink', 20, 10), measured: true },
    ],
    latest: {},
    overhang_limits: {
      printer_id: 1,
      material: 'PLA',
      overhang_angle: 55,
      bridge_length: 40,
      calibration_id: 12,
      updated_at: now,
    },
    fit: { printer_id: 1, material: 'PLA', clearance: 0.2, calibration_id: 8, updated_at: now },
  },
  '/calibrations': { calibrations: [calibration(1, 'flow', 'printed'), calibration(4, 'temp', 'sliced')] },
  '/calibrations/1': calibration(1, 'flow', 'printed', { choice: 3, result: { filament_flow_ratio: 0.96 } }),
  '/calibrations/2': calibration(2, 'pa', 'printed'),
  '/calibrations/3': calibration(3, 'pa', 'applied', {
    choice: 20,
    result: { enable_pressure_advance: true, pressure_advance: 0.038 },
    applied: {
      name: `${LONG} · kalibriert`,
      created: true,
      old: calibValues,
      new: { enable_pressure_advance: true, pressure_advance: 0.038 },
    },
  }),
  '/calibrations/4': calibration(4, 'temp', 'sliced'),
  '/calibrations/5': calibration(5, 'mvs', 'printed', { choice: 30, result: { filament_max_volumetric_speed: 21.5 } }),
  '/calibrations/6': calibration(6, 'fit', 'printed', { choice: 4, result: { xy_hole_compensation: 0.2 } }),
  '/calibrations/7': calibration(7, 'shrink', 'printed', {
    choice: 1,
    measured: { x: 99.4, y: 99.6, z: 9.9 },
    result: { filament_shrink: 99.5, filament_shrinkage_compensation_z: 99 },
  }),
  '/calibrations/8': calibration(8, 'fit', 'applied', {
    choice: 4,
    result: { xy_hole_compensation: 0.2 },
    applied: { name: null, created: true, old: { xy_hole_compensation: null }, new: { xy_hole_compensation: 0.2 } },
  }),
  '/calibrations/10': calibration(10, 'overhang', 'printed', {
    choice: 9,
    picks: { fin: 9, bridge: 4 },
    result: { overhang_angle: 65, bridge_length: 40 },
  }),
  '/calibrations/11': calibration(11, 'overhang', 'printed', { choice: 6, picks: { fin: 6 } }),
  '/calibrations/12': calibration(12, 'overhang', 'applied', {
    choice: 6,
    picks: { fin: 6, bridge: 4 },
    result: { overhang_angle: 55, bridge_length: 40 },
    applied: {
      name: null,
      created: false,
      old: { overhang_angle: 50, bridge_length: 30 },
      new: { overhang_angle: 55, bridge_length: 40 },
    },
  }),
  '/calibrations/limits': {
    limits: [
      { printer_id: 1, material: 'PLA', overhang_angle: 55, bridge_length: 40, calibration_id: 12, updated_at: now },
    ],
    match: {
      printer_id: 1,
      material: 'PLA',
      overhang_angle: 55,
      bridge_length: 40,
      calibration_id: 12,
      updated_at: now,
    },
  },
  '/calibrations/fits': {
    fits: [{ printer_id: 1, material: 'PLA', clearance: 0.2, calibration_id: 8, updated_at: now }],
  },
  '/onboarding': onboarding('check'),
  '/slices/77': { id: 77, status: 'done', result: { seconds: 900, grams_total: 4.2 } },
  '/files/1/scene': { bed: null, origin: [0, 0], plates: 1, items: [{ index: 0, m: null, name: LONG }], item_count: 1 },
};

/** Setup assistant (GET /onboarding) at a step, with printer 1 (long names, four slots). */
export function onboarding(step = 'check') {
  return {
    step: { step, printer_id: 1, done: step === 'done' },
    printers: [
      { id: 1, name: SHORT_LONG, model: 'snapmaker_u1', protocol: 'moonraker', host: 'printer.invalid', serial: null },
    ],
    samples: [{ id: 'orca-cube', title: LONG }],
    sample: 'orca-cube',
    push: true,
    detect_configured: true,
  };
}

/** POST answers the assistant needs: search hits with long names, test model, finished slice. */
export function onboardingPost(path) {
  if (path === '/printers/discover') {
    return {
      found: [
        {
          protocol: 'bambu',
          host: 'bambu.invalid',
          serial: LONG.slice(0, 40),
          name: SHORT_LONG,
          model: 'bambu_p1s',
          model_code: 'C11',
          lan_mode: false,
          port: null,
          via: 'ssdp',
          known: false,
        },
        {
          protocol: 'moonraker',
          host: 'printer.invalid',
          serial: null,
          name: SHORT_LONG,
          model: 'snapmaker_u1',
          port: 7125,
          via: 'scan',
          known: true,
        },
        {
          protocol: 'prusalink',
          host: `${LONG}.invalid`,
          serial: null,
          name: SHORT_LONG,
          model: null,
          port: null,
          via: 'mdns',
          known: false,
        },
        {
          protocol: 'anycubic',
          host: 'anycubic.invalid',
          serial: LONG.slice(0, 40),
          name: SHORT_LONG,
          model: null,
          printer_type: 'Anycubic Kobra S1 Max',
          lan_mode: false,
          port: null,
          via: 'scan',
          known: false,
        },
      ],
    };
  }
  if (/^\/samples\//.test(path)) return { ...file(1), analysis: analysis(1) };
  if (path === '/slices') return { id: 77, status: 'done', result: { seconds: 900, grams_total: 4.2 } };
  return {};
}

/** Answer for a path (unknown paths get an empty object and are noted in `missing`). */
// "print failed" help: suggestions for every problem (long names), the hint on the print page
const sug = (problem, field, before, after, unit, scope = 'model') => ({
  id: `${problem}.x`,
  problem,
  scope,
  field,
  before,
  after,
  unit,
  text_key: 'why_brim',
  params: {},
  change: { advanced: { [field]: after } },
});
export const troubleFeedback = {
  id: 1,
  job_id: 1,
  rating: 'bad',
  applied: [],
  profile_id: null,
  created_at: now,
  problems: [
    { id: 'stringing', detail: 'between' },
    { id: 'warping', detail: null },
    { id: 'layer_shift', detail: null },
  ],
  suggestions: [
    sug('stringing', 'filament_retraction_length', 0.8, 1.2, 'mm', 'material'),
    { id: 'stringing.tip.dry', problem: 'stringing', scope: 'tip', text_key: 'tip_dry' },
    { ...sug('warping', 'adhesion', 'auto', 'on', null), change: { basic: { adhesion: 'on' } } },
    { id: 'warping.tip.enclosure', problem: 'warping', scope: 'tip', text_key: 'tip_enclosure' },
    { id: 'warping.tip.clean_plate', problem: 'warping', scope: 'tip', text_key: 'tip_clean_plate' },
    { id: 'layer_shift.tip.belts', problem: 'layer_shift', scope: 'tip', text_key: 'tip_belts' },
    { id: 'layer_shift.tip.collision', problem: 'layer_shift', scope: 'tip', text_key: 'tip_collision' },
  ],
  context: { material: 'ABS', enclosed: false, extruder: 'direct', printer_id: 1, tool: 0, file_id: 1 },
  profile_offer: { printer_id: 1, tool: 0, slot: 'T1', profile: LONG, own: false },
};

// learning path (B5): every kind of step (done with a long result, skipped, next, without button), long slot names
const learnStep = (id, group, done, extra = {}) => ({
  id,
  group,
  kind: null,
  done,
  skipped: false,
  action: '/print',
  result: null,
  ...extra,
});
const learnResult = (values) => ({
  printer_id: 1,
  printer: SHORT_LONG,
  tool: 0,
  material: LONG.slice(0, 30),
  value: 1,
  values,
});
export const learnFixture = {
  hidden: false,
  skipped: ['multicolor'],
  done: 5,
  total: 12,
  next: 'calib_pa',
  steps: [
    learnStep('printer', 'start', true, { action: '/setup' }),
    learnStep('test_print', 'start', true, { action: '/print?samples=1' }),
    learnStep('calib_temp', 'calibrate', true, {
      kind: 'temp',
      action: '/more/calibrate',
      result: learnResult({ nozzle_temperature: 215, nozzle_temperature_initial_layer: 220 }),
    }),
    learnStep('calib_flow', 'calibrate', true, {
      kind: 'flow',
      action: '/more/calibrate',
      result: learnResult({ filament_flow_ratio: 0.96 }),
    }),
    learnStep('calib_pa', 'calibrate', false, { kind: 'pa', action: '/more/calibrate' }),
    learnStep('calib_retract', 'calibrate', false, { kind: 'retract', action: '/more/calibrate' }),
    learnStep('calib_mvs', 'calibrate', false, { kind: 'mvs', action: '/more/calibrate' }),
    learnStep('own_model', 'practice', true),
    learnStep('supports', 'practice', false),
    learnStep('brim', 'practice', false),
    learnStep('multicolor', 'practice', false, { skipped: true }),
    learnStep('rated_good', 'practice', false, { action: '/more/stats' }),
  ],
  slots: [
    {
      printer_id: 1,
      printer: SHORT_LONG,
      tool: 0,
      label: '1',
      material: LONG.slice(0, 30),
      color: '#FF3B30',
      done: ['temp', 'flow'],
    },
    {
      printer_id: 1,
      printer: SHORT_LONG,
      tool: 1,
      label: LONG.slice(0, 20),
      material: LONG.slice(0, 30),
      color: null,
      done: [],
    },
  ],
};

export function answer(path, missing) {
  if (path === '/learn') return learnFixture;
  if (path in answers) return answers[path];
  if (/^\/jobs\/\d+\/feedback$/.test(path)) return { feedback: null };
  if (/^\/files\/\d+\/prefs$/.test(path)) {
    return {
      next: {
        basic: { adhesion: 'on' },
        advanced: { filament_retraction_length: 1.2 },
        source: 'feedback:1',
        at: now,
        job_id: 1,
        items: [
          { id: 'a', problem: 'warping', field: 'adhesion', before: 'auto', after: 'on', unit: null },
          { id: 'b', problem: 'stringing', field: 'filament_retraction_length', before: 0.8, after: 1.2, unit: 'mm' },
        ],
      },
    };
  }
  if (/^\/slices\/\d+\/cost$/.test(path))
    return {
      cost: 0.25,
      currency: 'EUR',
      energy_kwh: 0.12,
      energy_cost: 0.04,
      cost_total: 0.29,
      power_w: 120,
      short: [],
    };
  if (/^\/printers\/\d+\/system-profiles$/.test(path))
    return { processes: [], filaments: [{ name: LONG, material: 'PLA' }] };
  if (/^\/files\/\d+\/prints$/.test(path)) {
    const settings = {
      quality: 'fine',
      supports: 'auto',
      adhesion: 'on',
      strength: 'normal',
      plate_type: 'textured',
      process: LONG,
      advanced: 3,
      edited: true,
    };
    const many = (id, status) => ({
      ...historyItem(id, status),
      settings,
      slice_ready: id === 1,
      filaments: Array.from({ length: 4 }, (_, i) => ({
        material: `${LONG}_${i}`,
        color: '#34C759',
        grams: 3,
        cost: 0.1,
        spool_id: null,
      })),
    });
    return { items: [many(1, 'done'), many(2, 'failed'), many(3, 'cancelled')], currency: 'EUR' };
  }
  if (/^\/printers\/\d+\/maintenance$/.test(path)) {
    return {
      printer_id: 1,
      due: ['bed', 'nozzle'],
      tasks: [
        {
          id: 'bed',
          unit: 'prints',
          interval: 10,
          default: 10,
          used: 12,
          due: true,
          reason: 'adhesion',
          done_at: now,
          notified: true,
        },
        {
          id: 'nozzle',
          unit: 'hours',
          interval: 150,
          default: 200,
          used: 1234.5,
          due: true,
          reason: null,
          done_at: null,
          notified: false,
        },
        {
          id: 'motion',
          unit: 'hours',
          interval: 0,
          default: 300,
          used: 20,
          due: false,
          reason: null,
          done_at: null,
          notified: false,
        },
        { id: 'hotend', unit: null, tool_offset: true, done_at: now, notified: false },
      ],
    };
  }
  // first layer (B7): printer 1 has its frame (banner, sheet), the others show the switch for the running print
  if (/^\/printers\/\d+\/firstlayer$/.test(path)) {
    return path.includes('/1/')
      ? { job_id: 1, on: true, open: false, shot: { job_id: 1, at: 1, image_url: 'firstlayer/good.svg' } }
      : { job_id: 2, on: false, open: true, shot: null };
  }
  if (/^\/jobs\/\d+\/objects$/.test(path))
    return { objects: [{ id: '1', name: LONG, polygon: [] }], skipped: [], bed: null };
  missing?.add(path);
  return {};
}

// a small binary STL (one cube), for the 3D view
export function cubeStl() {
  const v = [
    [0, 0, 0],
    [20, 0, 0],
    [20, 20, 0],
    [0, 20, 0],
    [0, 0, 20],
    [20, 0, 20],
    [20, 20, 20],
    [0, 20, 20],
  ];
  const faces = [
    [0, 2, 1],
    [0, 3, 2],
    [4, 5, 6],
    [4, 6, 7],
    [0, 1, 5],
    [0, 5, 4],
    [1, 2, 6],
    [1, 6, 5],
    [2, 3, 7],
    [2, 7, 6],
    [3, 0, 4],
    [3, 4, 7],
  ];
  const buf = Buffer.alloc(84 + faces.length * 50);
  buf.writeUInt32LE(faces.length, 80);
  faces.forEach((f, i) => {
    let o = 84 + i * 50 + 12;
    for (const idx of f)
      for (const c of v[idx]) {
        buf.writeFloatLE(c, o);
        o += 4;
      }
  });
  return buf;
}
