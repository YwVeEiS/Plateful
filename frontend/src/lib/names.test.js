import { test } from 'node:test';
import assert from 'node:assert/strict';
import { nameParts, shortName, splitTail } from './names.js';

test('nameParts breaks after separators and keeps every character', () => {
  const n = 'Super_Long_Model-name.v2 final.3mf';
  assert.deepEqual(nameParts(n), ['Super_', 'Long_', 'Model-', 'name.', 'v2 ', 'final.', '3mf']);
  assert.equal(nameParts(n).join(''), n);
  assert.deepEqual(nameParts('Ohnetrenner'), ['Ohnetrenner']);
  assert.deepEqual(nameParts(''), []);
  assert.deepEqual(nameParts(null), []);
});

test('splitTail keeps the ending and the version', () => {
  const n = 'Super_Long_Model_Name_with_many_parts_v2_final_FINAL_0.2mm_PLA_U1_4colors.3mf';
  const [head, tail] = splitTail(n);
  assert.equal(head + tail, n);
  assert.equal(tail, 'U1_4colors.3mf');
  assert.deepEqual(splitTail('Box_with_lid_v3_final.gcode.3mf'), ['Box_with_lid_', 'v3_final.gcode.3mf']);
  assert.deepEqual(splitTail('Box_v3_final.gcode.3mf'), ['Box_v3_final.gcode.3mf', '']);
  assert.deepEqual(splitTail('kurz.stl'), ['kurz.stl', '']);
  const [h2, t2] = splitTail('Sehr_langer_Dateiname_ohne_Endung_Version_12');
  assert.equal(t2, 'Version_12');
  assert.equal(h2 + t2, 'Sehr_langer_Dateiname_ohne_Endung_Version_12');
  assert.equal(splitTail('Sehr_langer_Dateiname_ohne_Leerzeichen_Seh')[1], 'chen_Seh');
});

test('shortName cuts in the middle for sentences', () => {
  const n = 'Super_Long_Model_Name_with_many_parts_v2_final_FINAL_0.2mm_PLA_U1_4colors';
  const s = shortName(n);
  assert.ok(s.length <= 48);
  assert.ok(s.startsWith('Super_Long_Model_Name'));
  assert.ok(s.endsWith('PLA_U1_4colors'));
  assert.equal(shortName('Clip'), 'Clip');
});
