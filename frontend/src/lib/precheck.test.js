// Pre-print check (B3): each check on its own, plus the material data it reads.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  precheck,
  checkSharedSlot,
  checkProfileFallback,
  checkBed,
  checkAms,
  checkEnclosure,
  checkDamp,
  checkSupports,
  checkStand,
  checkOrca,
  checkNozzle,
  checkLanes,
  checkAutoload,
  unloadedTools,
  tooDamp,
  EXTERNAL,
} from './precheck.js';
import { materialKey, bedFit, betterBed, enclosed, MATERIALS } from './materials.js';

const PLATES = ['textured', 'smooth', 'shimmer', 'supertack', 'cool', 'engineering'];
const bambu = { filamentSystem: 'ams', enclosed: true, plates: PLATES };
const u1 = { filamentSystem: 'toolchanger', enclosed: false, plates: ['textured', 'smooth', 'shimmer'] };
const slot = (index, label, extra = {}) => ({ index, label, ...extra });
const fil = (type, tool = null, i = 0) => ({ i, type, tool });
const ids = (xs) => xs.map((x) => x.id);

test('materials: names printers use', () => {
  assert.equal(materialKey('PLA Basic'), 'PLA');
  assert.equal(materialKey('petg hf'), 'PETG');
  assert.equal(materialKey('PCTG'), 'PETG');
  assert.equal(materialKey('PET-CF'), 'PET-CF');
  assert.equal(materialKey('PC'), 'PC');
  assert.equal(materialKey('PA6-CF'), 'PA');
  assert.equal(materialKey('PAHT-CF'), 'PA');
  assert.equal(materialKey('TPU 95A'), 'TPU');
  assert.equal(materialKey('Nylon'), 'PA');
  assert.equal(materialKey(''), null);
  assert.equal(materialKey('Holz'), null);
});

test('materials: every entry is complete', () => {
  for (const [k, m] of Object.entries(MATERIALS)) {
    assert.ok(m.beds && typeof m.ams === 'boolean', k);
    assert.ok(Array.isArray(m.dry) && m.dry.length === 2, k);
    assert.ok(['needed', 'better', null].includes(m.enclosure), k);
  }
});

test('materials: plates', () => {
  assert.equal(bedFit('PETG', 'smooth'), 'bad');
  assert.equal(bedFit('PLA', 'smooth'), 'good');
  assert.equal(bedFit('ASA', 'cool'), 'bad');
  assert.equal(bedFit('Holz', 'smooth'), null);
  assert.equal(betterBed(['PETG'], PLATES), 'textured');
  assert.equal(betterBed(['PA'], PLATES), 'engineering'); // PA only 'ok' on PEI
  assert.equal(betterBed(['PETG'], ['smooth']), null);
});

test('materials: closed chamber by model', () => {
  assert.equal(enclosed('bambu_p1s', { label: 'Bambu Lab P1S' }), true);
  assert.equal(enclosed('bambu_x1c', { label: 'Bambu Lab X1 Carbon' }), true);
  assert.equal(enclosed('snapmaker_u1', { label: 'Snapmaker U1' }), false);
  assert.equal(enclosed('user:7', null), false);
});

test('bed: PETG on smooth PEI → textured with one tap', () => {
  const r = checkBed({ printer: bambu, plate: 'smooth', filaments: [fil('PETG')] });
  assert.equal(r.length, 1);
  assert.deepEqual(r[0].fix, { plate: 'textured' });
  assert.equal(r[0].why, 'bed_why_stick');
  assert.deepEqual(r[0].vars, { mat: 'PETG', plate: 'smooth' });
});

test('bed: ASA on the Cool Plate is too cold', () => {
  const r = checkBed({ printer: bambu, plate: 'cool', filaments: [fil('ASA')] });
  assert.equal(r[0].why, 'bed_why_cold');
  assert.deepEqual(r[0].fix, { plate: 'textured' });
});

test('bed: ABS on SuperTack is too cold', () => {
  const r = checkBed({ printer: bambu, plate: 'supertack', filaments: [fil('ABS')] });
  assert.equal(r[0].why, 'bed_why_cold');
  assert.deepEqual(r[0].fix, { plate: 'textured' });
});

test('bed: TPU on SuperTack is not a matter of heat', () => {
  const r = checkBed({ printer: bambu, plate: 'supertack', filaments: [fil('TPU')] });
  assert.equal(r[0].why, 'bed_why_profile');
});

test('bed: the slicer flags a plate the profile marks as unsuitable', () => {
  const warnings = [{ code: 'bed_unsuitable', filaments: [1], plate: 'engineering' }];
  const r = checkBed({ printer: bambu, plate: 'engineering', filaments: [fil('PETG'), fil('PLA', null, 1)], warnings });
  assert.equal(r.length, 1);
  assert.equal(r[0].vars.mat, 'PLA');
  assert.equal(r[0].why, 'bed_why_profile');
  // a warning for another plate (the result before the plate changed) does not count
  assert.deepEqual(checkBed({ printer: bambu, plate: 'textured', filaments: [fil('PLA', null, 1)], warnings }), []);
});

test('bed: fine or unknown material → nothing', () => {
  assert.deepEqual(checkBed({ printer: bambu, plate: 'smooth', filaments: [fil('PLA')] }), []);
  assert.deepEqual(checkBed({ printer: bambu, plate: 'textured', filaments: [fil('PETG'), fil('TPU', null, 1)] }), []);
  assert.deepEqual(checkBed({ printer: bambu, plate: 'smooth', filaments: [fil(null)] }), []);
  assert.deepEqual(checkBed({ printer: null, plate: null, filaments: [fil('PETG')] }), []);
});

test('bed: two materials in one note, no fix when the printer has no better plate', () => {
  const r = checkBed({
    printer: { ...u1, plates: ['smooth'] },
    plate: 'smooth',
    filaments: [fil('PETG'), fil('TPU', null, 1)],
  });
  assert.equal(r.length, 1);
  assert.equal(r[0].vars.mat, 'PETG, TPU');
  assert.equal(r[0].fix, null);
});

test('ams: TPU in an AMS slot → external spool', () => {
  const tools = [slot(0, 'A1'), slot(EXTERNAL, 'ext')];
  const r = checkAms({ printer: bambu, tools, filaments: [fil('TPU', tools[0])] });
  assert.equal(r.length, 1);
  assert.deepEqual(r[0].fix, { tool: EXTERNAL, filament: 0 });
  assert.deepEqual(r[0].vars, { mat: 'TPU', slot: 'A1' });
});

test('ams: already external, PLA, or the U1 → nothing', () => {
  const tools = [slot(0, 'A1'), slot(EXTERNAL, 'ext')];
  assert.deepEqual(checkAms({ printer: bambu, tools, filaments: [fil('TPU', tools[1])] }), []);
  assert.deepEqual(checkAms({ printer: bambu, tools, filaments: [fil('PLA', tools[0])] }), []);
  assert.deepEqual(checkAms({ printer: u1, tools: [slot(0, '1')], filaments: [fil('TPU', slot(0, '1'))] }), []);
});

test('ams: several colours or no external spool → note without fix', () => {
  const tools = [slot(0, 'A1'), slot(1, 'A2'), slot(EXTERNAL, 'ext')];
  const r = checkAms({ printer: bambu, tools, filaments: [fil('TPU', tools[0]), fil('PLA', tools[1], 1)] });
  assert.equal(r[0].fix, null);
  assert.equal(checkAms({ printer: bambu, tools: tools.slice(0, 2), filaments: [fil('TPU', tools[0])] })[0].fix, null);
});

test('enclosure: ABS/ASA on an open printer only', () => {
  assert.deepEqual(ids(checkEnclosure({ printer: u1, filaments: [fil('ASA'), fil('ABS', null, 1)] })), [
    'enclosure:ASA+ABS',
  ]);
  assert.deepEqual(checkEnclosure({ printer: bambu, filaments: [fil('ASA')] }), []);
  assert.deepEqual(checkEnclosure({ printer: u1, filaments: [fil('PLA'), fil('PETG', null, 1)] }), []);
  assert.deepEqual(checkEnclosure({ printer: null, filaments: [fil('ASA')] }), []);
});

test('damp: Bambu level 1 is the dampest, 5 the driest', () => {
  assert.equal(tooDamp({ humidity_level: 1 }, 'mid'), true);
  assert.equal(tooDamp({ humidity_level: 2 }, 'mid'), true);
  assert.equal(tooDamp({ humidity_level: 3 }, 'mid'), false);
  assert.equal(tooDamp({ humidity_level: 3 }, 'high'), true);
  assert.equal(tooDamp({ humidity_level: 5 }, 'high'), false);
  assert.equal(tooDamp({ humidity: 45 }, 'mid'), true);
  assert.equal(tooDamp({ humidity: 25 }, 'high'), false);
  assert.equal(tooDamp({ humidity_level: 1 }, null), false); // PLA
  assert.equal(tooDamp({}, 'high'), false);
});

test('damp: PETG in a damp AMS → dry it', () => {
  const r = checkDamp({
    filaments: [fil('PETG', slot(0, 'A1', { humidity_level: 1 })), fil('PLA', slot(1, 'A2', { humidity_level: 1 }), 1)],
  });
  assert.deepEqual(ids(r), ['damp:PETG']);
  assert.deepEqual(r[0].vars, { mat: 'PETG', slot: 'A1', temp: 65, hours: 8 });
});

test('supports: overhangs found, supports off → turn on', () => {
  const smart = { supports: 'auto', adhesion: 'auto', footprint: 400, height: 20 };
  const r = checkSupports({ smart, basic: { supports: 'off' } });
  assert.deepEqual(r[0].fix, { basic: { supports: 'auto' } });
  assert.deepEqual(checkSupports({ smart, basic: { supports: 'auto' } }), []);
  assert.deepEqual(checkSupports({ smart: { ...smart, supports: 'off' }, basic: { supports: 'off' } }), []);
  assert.deepEqual(checkSupports({ smart, smartOff: true, basic: { supports: 'off' } }), []);
  assert.deepEqual(checkSupports({ smart: null, basic: { supports: 'off' } }), []);
});

test('stand: small contact area without brim, tall and narrow', () => {
  const small = { supports: 'off', adhesion: 'on', footprint: 40, height: 10 };
  assert.deepEqual(checkStand({ smart: small, basic: { adhesion: 'off' } })[0].fix, { basic: { adhesion: 'on' } });
  assert.deepEqual(checkStand({ smart: small, basic: { adhesion: 'on' } }), []);
  const tall = { supports: 'off', adhesion: 'on', footprint: 100, height: 80 };
  assert.equal(checkStand({ smart: tall, basic: { adhesion: 'off' } })[0].key, 'brim_tall');
  assert.deepEqual(ids(checkStand({ smart: tall, basic: { adhesion: 'on' } })), ['tall']);
  assert.deepEqual(checkStand({ smart: { ...tall, height: 20 }, basic: { adhesion: 'auto' } }), []);
});

test('orca: known warnings in plain words, the rest as Orca says it', () => {
  const warnings = [
    { code: 'orca', msg: 'bed_temperature_too_high_than_filament', error_code: '1000C001' },
    { code: 'orca', msg: 'the_actual_nozzle_hrc_smaller_than_the_required_nozzle_hrc' },
    { code: 'orca', msg: 'Floating regions detected' },
    { code: 'orca', msg: 'Something new' },
    { code: 'orca', msg: 'Something new' },
    { code: 'nozzle_too_soft' },
  ];
  const closed = checkOrca({ printer: bambu, warnings, basic: { supports: 'off' } });
  assert.deepEqual(ids(closed), ['orca:orca_bed_hot', 'orca:orca_floating', 'orca:Something new']);
  assert.deepEqual(closed[1].fix, { basic: { supports: 'auto' } });
  assert.equal(closed[2].key, 'orca_other');
  assert.equal(closed[2].vars.msg, 'Something new');
  // open printer: no door to open, the bed note would only confuse
  assert.deepEqual(ids(checkOrca({ printer: u1, warnings, basic: { supports: 'auto' } })), [
    'orca:orca_floating',
    'orca:Something new',
  ]);
});

test('nozzle stays, it cannot be hidden', () => {
  assert.equal(checkNozzle({ warnings: [{ code: 'nozzle_too_soft' }] })[0].sticky, true);
  assert.deepEqual(checkNozzle({ warnings: [] }), []);
});

test('precheck: all together, nothing for a plain PLA print', () => {
  const plain = {
    printer: bambu,
    plate: 'textured',
    tools: [slot(0, 'A1')],
    filaments: [fil('PLA', slot(0, 'A1', { humidity_level: 4 }))],
    smart: { supports: 'off', adhesion: 'auto', footprint: 400, height: 20 },
    basic: { supports: 'off', adhesion: 'auto' },
    warnings: [],
  };
  assert.deepEqual(precheck(plain), []);
  const risky = {
    ...plain,
    printer: u1,
    plate: 'smooth',
    filaments: [fil('PETG', slot(0, '1')), fil('ASA', slot(1, '2'), 1)],
  };
  assert.deepEqual(ids(precheck(risky)), ['bed:PETG:smooth', 'enclosure:ASA']);
});

test('lanes set by hand: filament n has to come from lane n', () => {
  const klipper = { filamentSystem: null, enclosed: false, plates: ['textured'], fixedLanes: true };
  const ok = [fil('PLA', slot(0, '1'), 0), fil('PLA', slot(1, '2'), 1)];
  assert.deepEqual(checkLanes({ printer: klipper, filaments: ok }), []);
  const swapped = [fil('PLA', slot(1, '2'), 0), fil('PLA', slot(0, '1'), 1)];
  const [it] = checkLanes({ printer: klipper, filaments: swapped });
  assert.equal(it.id, 'lanes');
  assert.deepEqual(it.vars, { n: '1, 2' });
  assert.deepEqual(it.fix, { lanes: true });
  assert.equal(it.sticky, true);
  assert.deepEqual(checkLanes({ printer: { ...klipper, fixedLanes: false }, filaments: swapped }), []);
  assert.deepEqual(checkLanes({ printer: null, filaments: swapped }), []);
  assert.ok(ids(precheck({ printer: klipper, filaments: swapped })).includes('lanes'));
});

test('colours sharing a slot without a swap: one warning with the slot labels, it cannot be hidden', () => {
  const warnings = [
    { code: 'shared_slot', slots: [{ tool: 3, filaments: [[0], [4]], colors: ['#000000', '#FF0000'] }] },
  ];
  const [w] = checkSharedSlot({ warnings, tools: [{ index: 3, label: 'T4' }] });
  assert.equal(w.key, 'shared_slot');
  assert.equal(w.vars.slots, 'T4');
  assert.equal(w.sticky, true);
  assert.equal(w.warn, true);
  assert.equal(checkSharedSlot({ warnings, tools: [] })[0].vars.slots, '4');
  assert.deepEqual(checkSharedSlot({ warnings: [] }), []);
});

test('materials without a profile of their own: PLA as a warning, a related profile as a tip', () => {
  const warnings = [
    {
      code: 'profile_fallback',
      filaments: [
        { filament: 1, material: 'PET-CF', profile: 'Generic PETG-CF @U1 0.4 nozzle', kind: 'family' },
        { filament: 2, material: 'PP', profile: 'Generic PLA @U1 0.4 nozzle', kind: 'none' },
        { filament: 3, material: 'PP', profile: 'Generic PLA @U1 0.4 nozzle', kind: 'none' },
      ],
    },
  ];
  const [none, family] = checkProfileFallback({ warnings });
  assert.equal(none.key, 'profile_none');
  assert.deepEqual(none.vars, { mat: 'PP', profile: 'Generic PLA @U1 0.4 nozzle' });
  assert.equal(none.warn, true);
  assert.equal(none.sticky, true);
  assert.equal(family.key, 'profile_family');
  assert.equal(family.vars.mat, 'PET-CF');
  assert.equal(family.warn, undefined);
  assert.deepEqual(checkProfileFallback({ warnings: [] }), []);
  assert.ok(precheck({ warnings }).some((x) => x.key === 'profile_none'));
});

test('U1: an unloaded tool with a spool is loaded before the start (note), one without a spool is a warning', () => {
  const printer = { ...u1, autoload: true };
  const filaments = [
    fil('PLA', slot(0, '1', { loaded: true, detected: true }), 0),
    fil('PLA', slot(2, '3', { loaded: false, detected: true }), 1),
    fil('PETG', slot(2, '3', { loaded: false, detected: true }), 2), // same tool: named once
    fil('PLA', slot(3, '4', { loaded: false, detected: false }), 3),
  ];
  assert.deepEqual(unloadedTools({ printer, filaments }), { load: ['3'], missing: ['4'] });
  const out = checkAutoload({ printer, filaments });
  assert.deepEqual(ids(out), ['no_spool:4', 'autoload:3']);
  assert.equal(out[0].warn, true);
  assert.deepEqual(out[1].vars, { slot: '3' });
  assert.ok(ids(precheck({ printer, filaments })).includes('autoload:3'));
  // printers that don't load by themselves: nothing (their start check says it)
  assert.deepEqual(checkAutoload({ printer: u1, filaments }), []);
  assert.deepEqual(checkAutoload({ printer: null, filaments }), []);
  // loaded state unknown (null): no note
  assert.deepEqual(checkAutoload({ printer, filaments: [fil('PLA', slot(1, '2', { loaded: null }), 0)] }), []);
});
