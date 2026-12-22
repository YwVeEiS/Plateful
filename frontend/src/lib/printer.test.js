// Printer logic of the card and page: capabilities instead of protocols, texts, temperatures, slots, jobs.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  caps,
  modelCaps,
  bedWidth,
  statusOf,
  controls,
  usableTools,
  toolLabel,
  swatchLabel,
  toolTitle,
  toolMaterial,
  toolDetails,
  assignChoices,
  nozzleLabel,
  tempText,
  cardTemps,
  activeNozzle,
  heaterRows,
  tempPresets,
  fanLabel,
  cameraOptions,
  pickCamera,
  prettyName,
  bambuText,
  reportText,
  reportKey,
  refillText,
  refillsDone,
  stageText,
  pauseText,
  jobTime,
  printerHistory,
  rateJob,
  lastEndedJob,
  showRepeat,
} from './printer.js';

// t: the key with its variables, known keys as in the locales
const KNOWN = {
  'printers.nozzle': 'Nozzle',
  'printers.bed': 'Bed',
  'printers.chamber': 'Chamber',
  'printers.external': 'External',
  'printers.empty_tool': 'Empty',
  'printers.not_loaded': 'not loaded',
  'printers.status.error': 'Error',
  'printers.stage.heating': 'Heating',
  'printers.bambu.0300400C': 'Print cancelled',
  'detail.loaded': 'loaded',
  'detail.off': 'Off',
  'detail.fan_part': 'Part fan',
  'detail.cam_main': 'Printer',
  'slots.manual': 'by hand',
};
const t = (k, v) => (KNOWN[k] ?? k) + (v ? ` ${JSON.stringify(v)}` : '');

// capabilities as /api/printers delivers them (backend/app/printers/*.py CAPS)
const BAMBU = {
  jog: true,
  temp_control: true,
  fan_control: 'always',
  speed_levels: 4,
  gcode_console: 'send',
  macros: false,
  filament_load: true,
  filament_unload: 'current',
  timelapses: true,
  skip_objects: 'ids',
  bed_size: [256, 256],
};
const KLIPPER = {
  ...BAMBU,
  gcode_console: 'log',
  macros: true,
  filament_unload: 'slot',
  skip_objects: 'defined',
  manual_lanes: true,
};
const ANYCUBIC = { temp_control: true, fan_control: 'printing', speed_levels: 3, experimental: 'anycubic' };
const printer = (capabilities, status = 'idle', extra = {}) => ({
  id: 1,
  model: 'm',
  capabilities,
  state: { status },
  ...extra,
});

test('caps: defaults where the backend says nothing', () => {
  assert.equal(caps(null).jog, false);
  assert.equal(caps(null).timelapse_default, true);
  assert.equal(caps(printer({ jog: true })).jog, true);
  assert.equal(caps(printer(undefined)).gcode_console, null);
});

test('modelCaps: the printer for its model, the catalog for another one', () => {
  const p = printer({ manual_lanes: true }, 'idle', { model: 'orca:Voron' });
  const catalog = { models: { snapmaker_u1: { capabilities: { manual_lanes: false } } } };
  assert.equal(modelCaps(p, 'orca:Voron', catalog).manual_lanes, true);
  assert.equal(modelCaps(p, '', catalog).manual_lanes, true);
  assert.equal(modelCaps(p, 'snapmaker_u1', catalog).manual_lanes, false);
  assert.equal(modelCaps(p, 'unknown', catalog).manual_lanes, false);
});

test('bedWidth: from the capabilities, 256 without', () => {
  assert.equal(bedWidth(printer({ bed_size: [270, 270] })), 270);
  assert.equal(bedWidth(printer({ bed_size: null })), 256);
  assert.equal(bedWidth(null), 256);
});

test('statusOf: busy and online', () => {
  assert.deepEqual(statusOf(null), { status: 'offline', busy: false, online: false });
  assert.deepEqual(statusOf({ status: 'paused' }), { status: 'paused', busy: true, online: true });
  assert.deepEqual(statusOf({ status: 'idle' }), { status: 'idle', busy: false, online: true });
});

test('controls: Bambu sends G-code without answers, unloads the current filament', () => {
  const c = controls(printer(BAMBU));
  assert.equal(c.jog, true);
  assert.equal(c.console && !c.consoleLog, true);
  assert.equal(c.macros, false);
  assert.equal(c.expert, true);
  assert.equal(c.unloadCurrent && !c.unloadSlot, true);
  assert.deepEqual(c.speeds, [1, 2, 3, 4]);
  assert.equal(c.fans && c.timelapses && c.skip && c.load && c.temps, true);
  assert.equal(c.experimental, null);
});

test('controls: Klipper shows the console, macros and unloads a slot', () => {
  const c = controls(printer(KLIPPER));
  assert.equal(c.consoleLog && c.macros && c.expert && c.unloadSlot, true);
  assert.equal(c.unloadCurrent, false);
});

test('controls: Anycubic: temperatures, three speeds, fans only while printing, no expert', () => {
  const idle = controls(printer(ANYCUBIC));
  assert.equal(idle.temps, true);
  assert.equal(idle.fans, false);
  assert.deepEqual(idle.speeds, [1, 2, 3]);
  assert.equal(idle.jog || idle.expert || idle.load || idle.unloadSlot || idle.timelapses || idle.skip, false);
  assert.equal(idle.experimental, 'anycubic');
  assert.equal(controls(printer(ANYCUBIC, 'printing')).fans, true);
});

test('controls: PrusaLink (all defaults) only status and print control', () => {
  const c = controls(printer({}));
  assert.equal(c.temps || c.jog || c.console || c.expert || c.fans || c.load || c.timelapses || c.skip, false);
  assert.deepEqual(c.speeds, []);
});

test('usableTools: the external spool only with something on it', () => {
  const tools = [{ index: 0 }, { index: 254, empty: true }, { index: 1, empty: true }];
  assert.deepEqual(
    usableTools(tools).map((x) => x.index),
    [0, 1],
  );
  assert.deepEqual(usableTools([{ index: 254, empty: false }]).length, 1);
  assert.deepEqual(usableTools(null), []);
});

test('slot labels and texts', () => {
  const ext = { index: 254, label: 'ext', type: 'PLA', vendor: 'X' };
  const a1 = { index: 0, label: 'A1', type: 'PLA', sub_type: 'Matte', loaded: false, vendor: 'V' };
  assert.equal(toolLabel(t, ext), 'External');
  assert.equal(toolLabel(t, a1), 'A1');
  assert.equal(toolLabel(t, null), undefined);
  assert.equal(swatchLabel(ext), 'E');
  assert.equal(swatchLabel(a1), 'A1');
  assert.equal(toolTitle(t, a1), 'A1 · PLA Matte · not loaded');
  assert.equal(toolTitle(t, { label: '2', empty: true }), '2 · Empty');
  assert.equal(toolMaterial(t, a1), 'PLA Matte');
  assert.equal(toolMaterial(t, { empty: true }), 'Empty');
  assert.equal(toolMaterial(t, {}), '?');
  assert.equal(toolDetails(t, a1, '120 g'), 'V · not loaded · 120 g');
  assert.equal(
    toolDetails(t, { ...ext, manual: true, loaded: true, profile: { name: 'P' } }),
    'External · by hand · P · loaded',
  );
});

test('assignChoices: matching material first, no archived or empty spools', () => {
  const spools = [
    { id: 1, material: 'pla' },
    { id: 2, material: 'PETG' },
    { id: 3, material: 'PLA', archived: true },
    { id: 4, material: 'PLA', remaining_weight: 0 },
  ];
  const r = assignChoices(spools, { type: 'PLA' });
  assert.deepEqual(
    r.match.map((x) => x.id),
    [1],
  );
  assert.deepEqual(
    r.other.map((x) => x.id),
    [2],
  );
  assert.deepEqual(assignChoices(spools, null), { match: [], other: [] });
});

test('temperatures on the card: second nozzle only in use or warm, rounded', () => {
  assert.equal(nozzleLabel(t, 0, 1), 'Nozzle');
  assert.equal(nozzleLabel(t, 1, 4), 'Nozzle 2');
  assert.equal(tempText({ cur: 214.6, target: 220 }), '215° / 220°');
  assert.equal(tempText({ cur: 25, target: 0 }), '25°');
  assert.equal(tempText({ cur: null }), '');
  const state = {
    temps: {
      nozzle: [
        { cur: 25, target: 0 },
        { cur: 30, target: 0 },
        { cur: 150, target: 0 },
        { cur: 25, target: 200 },
      ],
      bed: { cur: 60, target: 60 },
      chamber: { cur: 35 },
    },
  };
  assert.deepEqual(
    cardTemps(t, state).map((x) => [x.label, x.text, x.tool]),
    [
      ['Nozzle 1', '25°', 0],
      ['Nozzle 3', '150°', 2],
      ['Nozzle 4', '25° / 200°', 3],
      ['Bed', '60° / 60°', undefined],
      ['Chamber', '35°', undefined],
    ],
  );
  assert.deepEqual(cardTemps(t, {}), []);
});

test('activeNozzle / cardTemps: a toolchanger shows only the nozzle in use, with its colour', () => {
  const nozzle = [
    { cur: 150, target: 0 },
    { cur: 215, target: 220 },
    { cur: 170, target: 170 },
    { cur: 25, target: 0 },
  ];
  const tools = [
    { index: 0, color: '#FF0000' },
    { index: 1, color: '#00FF00' },
    { index: 2, color: null, empty: true },
    { index: 3, color: '#0000FF' },
  ];
  const state = { temps: { nozzle, bed: { cur: 60, target: 60 } }, tools, active_tool: 1 };
  assert.equal(activeNozzle(state), 1);
  assert.deepEqual(
    cardTemps(t, state).map((x) => [x.label, x.text, x.tool, x.color]),
    [
      ['Nozzle 2', '215° / 220°', 1, '#00FF00'],
      ['Bed', '60° / 60°', undefined, undefined],
    ],
  );
  // an empty tool: no colour
  assert.deepEqual(
    cardTemps(t, { ...state, active_tool: 2 }).map((x) => [x.key, x.color]),
    [
      ['nozzle2', null],
      ['bed', undefined],
    ],
  );
  // active one unknown or out of range: as before, nozzle 1 and the warm ones, no colour
  for (const active_tool of [null, undefined, 7, -1, 1.5]) {
    const s = { ...state, active_tool };
    assert.equal(activeNozzle(s), null);
    assert.deepEqual(
      cardTemps(t, s).map((x) => [x.key, x.color]),
      [
        ['nozzle0', undefined],
        ['nozzle1', undefined],
        ['nozzle2', undefined],
        ['bed', undefined],
      ],
    );
  }
  // one nozzle: active_tool is a slot (AMS) there, nothing changes
  const one = { temps: { nozzle: [{ cur: 200, target: 200 }] }, tools, active_tool: 3 };
  assert.equal(activeNozzle(one), null);
  assert.deepEqual(cardTemps(t, one), [{ key: 'nozzle0', label: 'Nozzle', text: '200° / 200°', tool: 0 }]);
});

test('heaterRows: every nozzle and the bed, with the target', () => {
  const rows = heaterRows(t, { temps: { nozzle: [{ cur: 200, target: 210 }], bed: { cur: 25, target: 0 } } });
  assert.deepEqual(
    rows.map((r) => [r.heater, r.index, r.label, r.value]),
    [
      ['nozzle', 0, 'Nozzle', '200° → 210°'],
      ['bed', 0, 'Bed', '25°'],
    ],
  );
  assert.equal(heaterRows(t, { temps: { nozzle: [{}, {}] } })[1].label, 'Nozzle 2');
});

test('tempPresets and fanLabel', () => {
  assert.deepEqual(
    tempPresets(t, 'bed').map((p) => p.v),
    [0, 60, 75, 100],
  );
  assert.deepEqual(
    tempPresets(t, 'nozzle').map((p) => p.v),
    [0, 215, 245, 260],
  );
  assert.equal(fanLabel(t, 'part'), 'Part fan');
  assert.equal(fanLabel(t, 'chamber_fan'), 'chamber fan');
});

test('cameras: labels and the shown one', () => {
  const cams = [
    { id: 'main', name: '' },
    { id: 'c1', name: 'Top' },
    { id: 'c2', name: '' },
  ];
  assert.deepEqual(
    cameraOptions(t, cams).map((c) => c.label),
    ['Printer', 'Top', 'detail.cam_n {"n":3}'],
  );
  assert.equal(pickCamera(cams, 'c1'), 'c1');
  assert.equal(pickCamera(cams, 'gone'), 'main');
  assert.equal(pickCamera(cams, null), 'main');
  assert.equal(pickCamera([], 'c1'), 'c1');
});

test('prettyName: file name to print name', () => {
  assert.equal(prettyName('gcodes/My_Part_2.gcode.3mf'), 'My Part');
  assert.equal(prettyName('cube.gcode'), 'cube');
  assert.equal(prettyName(''), '');
});

test('reportText: Bambu codes, HMS, Klipper text', () => {
  assert.equal(bambuText(t, '0300400C'), 'Print cancelled');
  assert.equal(bambuText(t, '12345678'), null);
  assert.equal(reportText(t, { error: 'bambu_0300400C' }), 'Print cancelled');
  assert.equal(reportText(t, { error: 'bambu_12345678' }), 'printers.reports_code {"code":"1234-5678"}');
  assert.equal(reportText(t, { error: 'Heater extruder not heating' }), 'Heater extruder not heating');
  assert.equal(
    reportText(t, { message: '0300120A_00020001 something' }),
    'printers.reports_code {"code":"0300-120A-0002-0001"}',
  );
  assert.equal(reportText(t, { message: 'Filament runout' }), 'Filament runout');
  assert.equal(reportText(t, {}), '');
});

test('reportKey: only paused or error with a message', () => {
  assert.equal(reportKey({ status: 'paused', message: 'm' }, 'de'), 'paused||m|de');
  assert.equal(reportKey({ status: 'error', error: 'e' }, 'en'), 'error|e||en');
  assert.equal(reportKey({ status: 'paused' }, 'de'), '');
  assert.equal(reportKey({ status: 'printing', message: 'm' }, 'de'), '');
  assert.equal(reportKey(null, 'de'), '');
});

test('refills: the running one and the ones done', () => {
  assert.equal(refillText(t, null), 'printers.refill.now_unknown');
  assert.equal(refillText(t, { from: '1' }), 'printers.refill.now_unknown {"from":"1"}');
  assert.equal(refillText(t, { from: '1', to: '1' }), 'printers.refill.now_same {"from":"1","to":"1"}');
  assert.equal(refillText(t, { from: '1', to: '2' }), 'printers.refill.now {"from":"1","to":"2"}');
  const refills = [{ from: '4', to: '3' }, { from: '1' }];
  assert.deepEqual(refillsDone({ status: 'printing', refills }), [{ from: '4', to: '3' }]);
  assert.deepEqual(refillsDone({ status: 'printing', stage: 'refilling', refills }), []);
  assert.deepEqual(refillsDone({ status: 'idle', refills }), []);
});

test('stageText: error, pause reason, stage', () => {
  assert.equal(stageText(t, { status: 'error' }), 'Error');
  assert.equal(stageText(t, { status: 'error', error: 'boom' }), 'boom');
  assert.equal(stageText(t, { status: 'error', error: 'boom' }, { text: 'Explained' }), 'Explained');
  assert.equal(stageText(t, { status: 'paused', message: 'Runout', stage: 'heating' }), 'Runout');
  assert.equal(stageText(t, { status: 'paused', stage: 'heating' }), 'Heating');
  assert.equal(stageText(t, { status: 'printing', stage: 'heating' }), 'Heating');
  assert.equal(stageText(t, { status: 'printing', stage: 'own_stage' }), 'own_stage');
  assert.equal(stageText(t, { status: 'printing' }), '');
  assert.equal(pauseText(t, { status: 'printing', message: 'x' }), '');
  assert.equal(pauseText(t, { status: 'paused', message: 'x' }, { text: 'y' }), 'y');
});

test('jobs: history, rating, print again', () => {
  const now = jobTime('2026-12-18 12:00:00');
  assert.equal(now, Date.parse('2026-12-18T12:00:00Z'));
  assert.equal(jobTime('2026-12-18T12:00:00Z'), now);
  assert.ok(Number.isNaN(jobTime(null)));
  const jobs = [
    { id: 5, printer_id: 1, status: 'printing' },
    { id: 4, printer_id: 1, status: 'done', started_at: 'x', finished_at: '2026-12-17 12:00:00' },
    { id: 3, printer_id: 2, status: 'done' },
    { id: 2, printer_id: 1, status: 'cancelled' },
  ];
  const history = printerHistory(jobs, 1);
  assert.deepEqual(
    history.map((j) => j.id),
    [4, 2],
  );
  assert.equal(printerHistory(jobs, 1, 1).length, 1);
  assert.equal(rateJob(history, now)?.id, 4);
  assert.equal(rateJob(history, now + 8 * 864e5), null);
  assert.equal(rateJob([{ finished_at: '2026-12-17 12:00:00' }], now), null); // never started

  assert.equal(lastEndedJob(jobs, 1), null); // the newest is still printing
  const ended = lastEndedJob(jobs.slice(1), 1);
  assert.equal(ended.id, 4);
  assert.equal(lastEndedJob([{ id: 1, printer_id: 1, status: 'done' }], 1), null); // never started

  assert.equal(showRepeat('finished', ended, now), true);
  assert.equal(showRepeat('idle', ended, now), false); // done: only while the plate still holds it
  const cancelled = { ...ended, status: 'cancelled' };
  const soon = now - 864e5 + 3600e3; // an hour after it ended
  assert.equal(showRepeat('idle', cancelled, soon), true);
  assert.equal(showRepeat('error', cancelled, soon), true);
  assert.equal(showRepeat('error', cancelled, now), false); // a day later
  assert.equal(showRepeat('printing', cancelled, soon), false);
  assert.equal(showRepeat('finished', null, now), false);
});
