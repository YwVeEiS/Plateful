// Step logic of the setup assistant (lib/onboarding.js).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  STEPS,
  TOTAL,
  stepNumber,
  nextStep,
  prevStep,
  resume,
  knownPrinter,
  connectKind,
  validAccessCode,
  mergeHits,
  unknownSlots,
  firstLoadedSlot,
  defaultPlate,
  testPrintState,
} from './onboarding.js';

test('Schritte der Reihe nach', () => {
  assert.deepEqual(STEPS, ['search', 'connect', 'check', 'plate', 'test', 'done']);
  assert.equal(TOTAL, 5);
  assert.equal(stepNumber('search'), 1);
  assert.equal(stepNumber('test'), 5);
  assert.equal(nextStep('search'), 'connect');
  assert.equal(nextStep('test'), 'done');
  assert.equal(nextStep('done'), 'done');
  assert.equal(nextStep('quatsch'), 'search');
  assert.equal(prevStep('plate'), 'check');
  assert.equal(prevStep('check'), 'search', 'nicht nochmal verbinden');
  assert.equal(prevStep('search'), 'search');
});

test('Fortsetzen: Schritte ab Prüfen brauchen den Drucker', () => {
  const printers = [{ id: 3 }];
  assert.deepEqual(resume(null, printers), { step: 'search', printerId: null });
  assert.deepEqual(resume({ step: 'plate', printer_id: 3 }, printers), { step: 'plate', printerId: 3 });
  assert.deepEqual(resume({ step: 'plate', printer_id: 9 }, printers), { step: 'search', printerId: null });
  assert.deepEqual(resume({ step: 'connect', printer_id: 3 }, printers), { step: 'search', printerId: null });
  assert.deepEqual(resume({ step: 'done', printer_id: 3, done: true }, printers), { step: 'search', printerId: 3 });
  assert.deepEqual(resume({ step: 'fliegen' }, printers), { step: 'search', printerId: null });
});

test('schon eingerichtet: über Adresse oder Seriennummer', () => {
  const printers = [
    { id: 1, host: '10.0.0.9', serial: null },
    { id: 2, host: '10.0.0.20', serial: 'S1' },
  ];
  assert.equal(knownPrinter({ host: '10.0.0.9' }, printers), 1);
  assert.equal(knownPrinter({ host: '10.0.0.99', serial: 'S1' }, printers), 2);
  assert.equal(knownPrinter({ host: '10.0.0.50', serial: null }, printers), null);
});

test('Verbinden je Drucker', () => {
  assert.equal(connectKind({ protocol: 'moonraker' }), 'none');
  assert.equal(connectKind({ protocol: 'bambu', lan_mode: true }), 'bambu');
  assert.equal(connectKind({ protocol: 'bambu', lan_mode: false }), 'bambu_lan');
  assert.equal(connectKind({ protocol: 'bambu' }), 'bambu', 'von Hand: kein SSDP-Wert');
  assert.equal(connectKind({ protocol: 'prusalink' }), 'prusa');
  assert.equal(connectKind({ protocol: 'anycubic', lan_mode: true }), 'anycubic');
  assert.equal(connectKind({ protocol: 'anycubic', lan_mode: false }), 'anycubic_lan');
});

test('Zugangscode: 8 Zeichen', () => {
  assert.ok(validAccessCode('12345678'));
  assert.ok(validAccessCode(' ab12CD34 '));
  assert.ok(!validAccessCode('1234567'));
  assert.ok(!validAccessCode('1234 5678'));
  assert.ok(!validAccessCode(null));
});

test('zwei Suchläufe zusammenführen', () => {
  const a = [{ host: '10.0.0.9', model: null, name: 'U1' }];
  const b = [
    { host: '10.0.0.9', model: 'snapmaker_u1', name: 'X' },
    { host: '10.0.0.20', model: 'bambu_p1s' },
  ];
  const m = mergeHits(a, b);
  assert.equal(m.length, 2);
  assert.deepEqual(m[0], { host: '10.0.0.9', model: 'snapmaker_u1', name: 'U1' });
});

test('Slots: unbekannte und erster geladener', () => {
  const tools = [
    { index: 0, loaded: false, empty: true, type: null },
    { index: 1, loaded: true, empty: false, type: null },
    { index: 2, loaded: true, empty: false, type: 'PLA' },
  ];
  assert.deepEqual(
    unknownSlots(tools).map((t) => t.index),
    [1],
  );
  assert.equal(firstLoadedSlot(tools), 2);
  assert.equal(firstLoadedSlot([]), null);
  assert.equal(firstLoadedSlot([{ index: 254, type: 'PETG' }]), 254, 'externe Spule zählt auch');
});

test('Druckplatte vorbelegen', () => {
  const model = { plates: ['textured', 'smooth'], default_plate: 'textured' };
  assert.equal(defaultPlate({ settings: { plate: 'smooth' } }, model), 'smooth');
  assert.equal(defaultPlate({ settings: { plate: 'cool' } }, model), 'textured');
  assert.equal(defaultPlate(null, { plates: ['smooth'] }), 'smooth');
  assert.equal(defaultPlate(null, null), null);
});

test('Zustand des Testdrucks', () => {
  const pr = (status) => ({ state: { status } });
  assert.equal(testPrintState(null, pr('finished')), null, 'alter Druck zählt nicht');
  assert.equal(testPrintState({ status: 'sending' }, pr('idle')), 'sending');
  assert.equal(testPrintState({ status: 'printing' }, pr('preparing')), 'printing');
  assert.equal(testPrintState({ status: 'printing' }, pr('finished')), 'finished');
  assert.equal(testPrintState({ status: 'printing' }, pr('error')), 'failed');
  assert.equal(testPrintState({ status: 'done' }, pr('idle')), 'finished');
  assert.equal(testPrintState({ status: 'cancelled' }, pr('idle')), 'failed');
});
