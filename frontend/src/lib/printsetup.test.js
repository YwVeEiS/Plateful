// Rules of the print setup (printsetup.js): capabilities, printer change, settings, mapping, print again.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_BED,
  capsOf,
  bedOf,
  hasStartOptions,
  autoFlowOf,
  startOptions,
  printerBusy,
  plateNeedsConfirm,
  finishedJobName,
  preselectPrinter,
  isSys,
  resetForPrinter,
  basicFrom,
  basicToSave,
  profileIds,
  profileNames,
  warpType,
  smartAdhesion,
  applyNext,
  validMixes,
  mixNeed,
  baseFilament,
  shownFilaments,
  fitMapping,
  followShown,
  againProfiles,
  againMapping,
  sliceKey,
  sliceEnded,
  sliceErrorCode,
} from './printsetup.js';

// as the backend delivers them (manager.capabilities_for)
const U1 = { bed_size: [270, 270], bed_level_option: true, timelapse_option: true, auto_flow_dynamics: false };
const P1S = { bed_size: [256, 256], bed_level_option: true, timelapse_option: true, auto_flow_dynamics: false };
const X1C = { ...P1S, auto_flow_dynamics: true };
const KLIPPER = { bed_size: [300, 250], bed_level_option: false, timelapse_option: false };
const OPTIONS = { bed_level: true, flow_cali: true, timelapse: false };

test('capabilities: the printer’s, else its model’s from the catalog, else none', () => {
  assert.equal(capsOf({ capabilities: U1 }, { capabilities: P1S }), U1);
  assert.equal(capsOf({}, { capabilities: P1S }), P1S);
  assert.deepEqual(capsOf(null, null), {});
});

test('build plate from the profile, 256 mm without one', () => {
  assert.equal(bedOf(U1), 270);
  assert.equal(bedOf(P1S), 256);
  assert.equal(bedOf(KLIPPER), 300);
  assert.equal(bedOf({ bed_size: null }), DEFAULT_BED);
  assert.equal(bedOf({}), DEFAULT_BED);
  assert.equal(bedOf({ bed_size: [0, 0] }), DEFAULT_BED);
});

test('start options: switches only where the printer has them', () => {
  assert.equal(hasStartOptions(U1), true);
  assert.equal(hasStartOptions(P1S), true);
  assert.equal(hasStartOptions(KLIPPER), false);
  assert.equal(hasStartOptions({}), false);
  assert.equal(autoFlowOf(X1C), true);
  assert.equal(autoFlowOf(P1S), false);
  assert.equal(autoFlowOf(U1), false);
});

test('start options sent: flow calibration only for printers that measure it', () => {
  assert.deepEqual(startOptions(X1C, OPTIONS), { bed_level: true, timelapse: false, flow_cali: true });
  assert.deepEqual(startOptions(X1C, { ...OPTIONS, flow_cali: false }), {
    bed_level: true,
    timelapse: false,
    flow_cali: false,
  });
  assert.deepEqual(startOptions(P1S, OPTIONS), { bed_level: true, timelapse: false });
  assert.deepEqual(startOptions(U1, { ...OPTIONS, timelapse: true }), { bed_level: true, timelapse: true });
  assert.deepEqual(startOptions(KLIPPER, OPTIONS), { bed_level: true, timelapse: false });
});

test('printer state: busy, plate to clear, name of the last print', () => {
  assert.equal(printerBusy({ state: { status: 'printing' } }), true);
  assert.equal(printerBusy({ state: { status: 'preparing' } }), true);
  assert.equal(printerBusy({ state: { status: 'idle' } }), false);
  assert.equal(printerBusy(null), false);
  const done = { state: { status: 'finished' }, plate_clear: false };
  assert.equal(plateNeedsConfirm(done, 'print', false), true);
  assert.equal(plateNeedsConfirm(done, 'print', true), false);
  assert.equal(plateNeedsConfirm(done, 'queue', false), false);
  assert.equal(plateNeedsConfirm({ ...done, plate_clear: true }, 'print', false), false);
  assert.equal(finishedJobName({ job_name: 'Cube_2.gcode.3mf' }), 'Cube');
  assert.equal(finishedJobName({ job_file: 'Vase.gcode' }), 'Vase');
  assert.equal(finishedJobName(undefined), '');
});

test('preselected printer: last used if online, else idle, else online, else the first', () => {
  const ps = [
    { id: 1, state: { status: 'offline' } },
    { id: 2, state: { status: 'printing' } },
    { id: 3, state: { status: 'idle' } },
  ];
  assert.equal(preselectPrinter(ps, 2).id, 2);
  assert.equal(preselectPrinter(ps, 1).id, 3);
  assert.equal(preselectPrinter(ps.slice(0, 2), 9).id, 2);
  assert.equal(preselectPrinter(ps.slice(0, 1), 9).id, 1);
});

test('printer change: its bed type, levelling on, flow calibration off, no Orca profiles of the other one', () => {
  const own = [7, null];
  const r = resetForPrinter({ processProfile: 'sys:0.20mm', filProfiles: own }, { settings: { plate: 'smooth' } }, {});
  assert.deepEqual(r, {
    plateType: 'smooth',
    bed_level: true,
    flow_cali: false,
    processProfile: null,
    filProfiles: own,
  });
  assert.equal(r.filProfiles, own); // unchanged: same array
  const r2 = resetForPrinter(
    { processProfile: 5, filProfiles: ['sys:PLA', 3] },
    { settings: {} },
    {
      default_plate: 'cool',
    },
  );
  assert.equal(r2.plateType, 'cool');
  assert.equal(r2.processProfile, 5);
  assert.deepEqual(r2.filProfiles, [null, 3]);
  assert.equal(resetForPrinter({ processProfile: null, filProfiles: [] }, null, null).plateType, 'textured');
  assert.equal(isSys('sys:x'), true);
  assert.equal(isSys(3), false);
});

test('basic settings: quality, strength and decor remembered, the rest from the model', () => {
  assert.deepEqual(basicFrom(null), { quality: 'standard', supports: 'off', adhesion: 'auto', strength: 'normal' });
  assert.deepEqual(basicFrom('{"quality":"fine","strength":"strong","finish":"decor","supports":"auto"}'), {
    quality: 'fine',
    supports: 'off',
    adhesion: 'auto',
    strength: 'strong',
    finish: 'decor',
  });
  assert.equal(basicFrom('{"finish":"other"}').finish, undefined);
  assert.equal(basicFrom('not json').quality, 'standard');
  assert.equal(basicFrom('null').quality, 'standard');
  assert.deepEqual(JSON.parse(basicToSave({ quality: 'fast', supports: 'auto', strength: 'light' })), {
    quality: 'fast',
    strength: 'light',
  });
});

test('profiles per filament: own ids and Orca names apart', () => {
  const p = [4, 'sys:Generic PLA'];
  assert.deepEqual(profileIds(p, 3), [4, null, null]);
  assert.deepEqual(profileNames(p, 3), [null, 'Generic PLA', null]);
});

test('smart settings: brim for warping materials or a small footprint', () => {
  assert.equal(warpType(['pla', 'asa', 'abs']), 'ASA');
  assert.equal(warpType(['PLA', null]), null);
  assert.equal(warpType(['PA-CF']), 'PA-CF');
  assert.equal(smartAdhesion(null, 'ABS'), null);
  assert.equal(smartAdhesion({ adhesion: 'auto' }, null), 'auto');
  assert.equal(smartAdhesion({ adhesion: 'auto' }, 'ABS'), 'on');
  assert.equal(smartAdhesion({ adhesion: 'on' }, null), 'on');
});

test('"Something went wrong" suggestion: settings taken, marked as picked by hand', () => {
  const now = { basic: { quality: 'standard', supports: 'off' }, advanced: {}, advancedOn: false, manual: {} };
  now.manual = { supports: false, adhesion: false };
  const r = applyNext(now, { basic: { supports: 'auto' }, advanced: { wall_loops: 3 } });
  assert.deepEqual(r.basic, { quality: 'standard', supports: 'auto' });
  assert.deepEqual(r.manual, { supports: true, adhesion: false });
  assert.deepEqual(r.advanced, { wall_loops: 3 });
  assert.equal(r.advancedOn, true);
  assert.equal(now.manual.supports, false); // the old ones stay for undo
  const r2 = applyNext(now, { basic: { quality: 'fine' } });
  assert.equal(r2.advanced, now.advanced);
  assert.equal(r2.advancedOn, false);
});

test('mixed colours: only of existing, different filaments', () => {
  const mixes = [
    { a: 1, b: 2 },
    { a: 2, b: 2 },
    { a: 1, b: 4 },
  ];
  assert.deepEqual(validMixes(mixes, 3), [{ a: 1, b: 2 }]);
  assert.equal(mixNeed(mixes), 4);
  assert.equal(mixNeed([]), 0);
  assert.equal(baseFilament('m1', 1), 'm1');
  assert.equal(baseFilament('m2', 1), null);
  assert.equal(baseFilament('', 1), null);
});

test('shown colours: those of the chosen plates, plus painted, parts and mixes', () => {
  const plates = [{ index: 1, filaments: [0] }, { index: 2, filaments: [2] }, { index: 3 }];
  const base = { count: 4, baseCount: 4, plates, chosen: [1], painted: false, partsKey: '', partsMax: 0, mixes: [] };
  assert.deepEqual(shownFilaments(base), [0]);
  assert.deepEqual(shownFilaments({ ...base, chosen: [1, 2] }), [0, 2]);
  assert.deepEqual(shownFilaments({ ...base, chosen: [3] }), [0, 1, 2, 3]); // plate without info
  assert.deepEqual(shownFilaments({ ...base, painted: true }), [0, 1, 2, 3]);
  assert.deepEqual(shownFilaments({ ...base, count: 5 }), [0, 4]); // painted colour beyond the file's
  assert.deepEqual(shownFilaments({ ...base, partsKey: 'k', partsMax: 2 }), [0, 1]);
  assert.deepEqual(shownFilaments({ ...base, mixes: [{ a: 1, b: 4 }] }), [0, 3]);
  assert.deepEqual(shownFilaments({ ...base, plates: [{ index: 1, filaments: [] }] }), [0, 1, 2, 3]);
});

test('mapping fits the tools: kept, extended, cut, or mapped anew', () => {
  const tools = [{ index: 0 }, { index: 1 }, { index: 2 }];
  const auto = () => [2, 1, 0];
  const m = [1, 0];
  assert.equal(fitMapping(m, 2, tools, auto), m);
  assert.deepEqual(fitMapping([1, 5], 2, tools, auto), [2, 1, 0]); // slot gone
  assert.deepEqual(fitMapping([1, 5], 2, [], auto), [1, 5]); // no tools known: keep
  assert.deepEqual(fitMapping(m, 3, tools, auto), [1, 0, 0]); // painted colour added
  assert.deepEqual(fitMapping([1, 0, 2], 2, tools, auto), [1, 0]); // removed again
  assert.deepEqual(fitMapping([], 3, tools, auto), [2, 1, 0]);
});

test('hidden filaments follow the first shown one, a new shown one gets a free tool', () => {
  const tools = [{ index: 0 }, { index: 1 }, { index: 2 }, { index: 254 }];
  const usable = () => tools;
  const match = (i, free) => free[0].index;
  const m = [1, 1, 1];
  assert.equal(followShown(m, [0], [0], usable, match), m); // nothing to do: same array
  assert.deepEqual(followShown([1, 2, 0], [0], null, usable, match), [1, 1, 1]);
  assert.deepEqual(followShown([1, 1, 1], [0, 2], [0], usable, match), [1, 1, 0]);
  // no free tool: keeps its own
  const two = () => [{ index: 1 }, { index: 254 }];
  assert.deepEqual(followShown([1, 1, 1], [0, 2], [0], two, match), [1, 1, 1]);
});

test('print again: profiles of the earlier slice, Orca’s win', () => {
  assert.deepEqual(againProfiles({}, 3, [1]), { processProfile: 3, filProfiles: [1] });
  const p = {
    profiles: { process: { id: 9 }, filaments: { 1: { id: 4 } } },
    system_profiles: { filaments: { 0: 'Generic PLA' } },
  };
  assert.deepEqual(againProfiles(p, null, [7]), { processProfile: 9, filProfiles: ['sys:Generic PLA', 4] });
  assert.equal(againProfiles({ system_profiles: { process: '0.20mm' } }, 9, []).processProfile, 'sys:0.20mm');
});

test('print again: mapping with other slots from the link, null when it doesn’t fit', () => {
  const valid = new Set([0, 1, 2]);
  assert.deepEqual(againMapping([0, 1, 2], 2, valid, ''), [0, 1]);
  assert.deepEqual(againMapping([0, 1], 2, valid, '1:2,0:9,5:0'), [0, 2]);
  assert.equal(againMapping([0, 3], 2, valid, ''), null);
  assert.equal(againMapping([0], 2, valid, ''), null);
  assert.equal(againMapping(null, 1, valid, ''), null);
});

test('slice key: another setting makes the result stale, viewing another chosen plate doesn’t', () => {
  const d = {
    printerId: 1,
    useCreator: false,
    plate: 1,
    morePlates: [2],
    mapping: [0],
    basic: { quality: 'standard' },
    plateType: 'textured',
    advancedOn: false,
    advanced: { wall_loops: 3 },
    processProfile: null,
    filProfileIds: [null],
    filNames: [null],
    edit: null,
    extraEdits: [],
    paint: null,
    paintVersion: 4,
    partsKey: '',
    validMixes: [],
    baseFil: '',
  };
  const k = sliceKey(d);
  assert.equal(sliceKey({ ...d, plate: 2, morePlates: [1] }), k);
  assert.equal(sliceKey({ ...d, paintVersion: 5 }), k); // not painted
  assert.notEqual(sliceKey({ ...d, advancedOn: true }), k);
  assert.notEqual(sliceKey({ ...d, mapping: [1] }), k);
  assert.notEqual(sliceKey({ ...d, paint: [], paintVersion: 5 }), k);
});

test('slice status and error code', () => {
  assert.equal(sliceEnded('done'), true);
  assert.equal(sliceEnded('device'), false);
  assert.equal(sliceErrorCode({ error: '{"code":"orca_crash"}' }), 'orca_crash');
  assert.equal(sliceErrorCode({ error: 'boom' }), 'slice_failed');
  assert.equal(sliceErrorCode({ error: null }), 'slice_failed');
});
