// Purpose chips (B8): shortcuts over the basic settings, and the help texts for the basic settings.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import de from './locales/de/purpose.js';
import en from './locales/en/purpose.js';
import { PARTS } from './explain.js';
import { PURPOSES, HELP, matches, applyPurpose, changes, suggestMaterial } from './purpose.js';

const t = (k, p) => (p?.v ? `${k}=${p.v}` : k);

test('Vorlage setzt nur vorhandene Werte', () => {
  const b = { quality: 'standard', supports: 'auto', adhesion: 'on', strength: 'normal' };
  applyPurpose('decor', b);
  assert.deepEqual(b, { quality: 'fine', supports: 'auto', adhesion: 'on', strength: 'light', finish: 'decor' });
  assert.ok(matches('decor', b));
  applyPurpose('part', b);
  assert.equal(b.finish, undefined);
  assert.equal(b.supports, 'auto');
  assert.ok(matches('part', b) && !matches('decor', b));
});

test('von Hand geändert: Vorlage passt nicht mehr', () => {
  const b = applyPurpose('test', { quality: 'standard', strength: 'normal' });
  assert.ok(matches('test', b));
  b.quality = 'fine';
  assert.ok(!matches('test', b));
});

test('eigenes Prozessprofil: Qualität bleibt', () => {
  const b = applyPurpose('decor', { quality: 'standard', strength: 'normal' }, false);
  assert.equal(b.quality, 'standard');
  assert.ok(matches('decor', b, false) && !matches('decor', b, true));
  assert.deepEqual(
    changes('decor', t, false).map((c) => c.key),
    ['strength', 'decor'],
  );
});

test('Satz: was sich ändert', () => {
  assert.deepEqual(changes('decor', t), [
    { key: 'quality', params: { v: 'print.q.fine' } },
    { key: 'strength', params: { v: 'print.st.light' } },
    { key: 'decor', params: {} },
  ]);
});

test('Draußen schlägt ASA vor', () => {
  assert.equal(suggestMaterial('outdoor', ['PLA Basic']), 'ASA');
  assert.equal(suggestMaterial('outdoor', ['ASA', 'PLA']), 'ASA');
  assert.equal(suggestMaterial('outdoor', []), 'ASA');
  assert.equal(suggestMaterial('outdoor', ['ASA Aero', 'asa']), null);
  assert.equal(suggestMaterial('part', ['PLA']), null);
});

test('nur gültige Grundwerte', () => {
  for (const p of Object.values(PURPOSES)) {
    assert.ok(['fast', 'standard', 'fine'].includes(p.quality));
    assert.ok(['light', 'normal', 'strong'].includes(p.strength));
  }
});

for (const [lang, dict] of [
  ['de', de],
  ['en', en],
]) {
  test(`${lang}: Texte vollständig`, () => {
    const d = dict.purpose;
    for (const id of Object.keys(PURPOSES)) assert.ok(d.p[id], `${lang}: p.${id}`);
    for (const k of ['quality', 'strength', 'decor']) assert.ok(d.change[k], `${lang}: change.${k}`);
    assert.ok(d.title && d.sets.includes('{list}') && d.material.includes('{m}'));
    assert.deepEqual(Object.keys(d.help).sort(), [...HELP].sort());
    for (const k of HELP) {
      for (const p of PARTS) {
        const s = d.help[k][p];
        assert.ok(typeof s === 'string' && s.trim().length > 10 && s.length <= 260, `${lang}: help.${k}.${p}`);
      }
    }
  });
}
