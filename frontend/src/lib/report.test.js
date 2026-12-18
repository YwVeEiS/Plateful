// "What does this message mean?" (B2): view of the explain items, texts complete in de/en.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import baseDe from './locales/de.js';
import baseEn from './locales/en.js';
import { mergeAreas } from './locales/merge.js';
import { TOPICS, KLIPPER, reportView, heaterName, codeText } from './report.js';

async function dict(base, lang) {
  const parts = {};
  for (const f of readdirSync(new URL(`./locales/${lang}/`, import.meta.url)).filter((x) => x.endsWith('.js'))) {
    parts[f] = (await import(`./locales/${lang}/${f}`)).default;
  }
  return mergeAreas(base, parts);
}
const lookup = (o, key) => key.split('.').reduce((a, k) => (a == null ? a : a[k]), o);
const de = await dict(baseDe, 'de');
const en = await dict(baseEn, 'en');
const tr = (d) => (key, vars) => {
  let s = lookup(d, key);
  if (typeof s !== 'string') return key;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => vars[k] ?? m);
  return s;
};
const backend = readFileSync(new URL('../../../backend/app/printers/errors.py', import.meta.url), 'utf8');

test('Bambu HMS code: text from the backend, steps by topic, wiki link, code', () => {
  const v = reportView(tr(de), [
    {
      kind: 'hms',
      code: '0300020000010001',
      display: '0300_0200_0001_0001',
      text: 'Die Düsentemperatur ist abnormal.',
      topic: 'nozzle_heater',
      wiki: 'https://e.bambulab.com/x',
    },
  ]);
  assert.equal(v.text, 'Die Düsentemperatur ist abnormal.');
  assert.equal(v.code, '0300-0200-0001-0001');
  assert.equal(v.wiki, 'https://e.bambulab.com/x');
  assert.equal(v.steps.length, 3);
  assert.equal(v.steps[0], de.report.topic.nozzle_heater.s1);
});

test('Bambu code without text: the code, still steps and link; own text wins for print_error', () => {
  const v = reportView(tr(en), [{ kind: 'hms', display: '0C00_0300_0003_000B', text: null, topic: 'odd', wiki: 'w' }]);
  assert.equal(v.text, en.printers.reports_code.replace('{code}', '0C00-0300-0003-000B'));
  assert.deepEqual(v.steps, Object.values(en.report.topic.general));
  const own = (c) => (c === '03008009' ? 'own' : null);
  const items = [
    { kind: 'print_error', code: '03008009', display: '0300_8009', text: 'HMS', topic: 'bed_heater', wiki: 'w' },
    { kind: 'hms', display: '0700_2000_0002_0001', text: 'AMS A', topic: 'ams' },
  ];
  const w = reportView(tr(en), items, own);
  assert.equal(w.text, 'own');
  assert.deepEqual(w.more, ['AMS A']);
});

test('Klipper message: text with the heater name, steps, no wiki', () => {
  const v = reportView(tr(de), [
    {
      kind: 'klipper',
      key: 'heater_not_heating',
      params: { heater: 'extruder' },
      raw: 'Heater extruder not heating at expected rate',
    },
  ]);
  assert.equal(v.text, 'Düse heizt nicht schnell genug. Zur Sicherheit hat der Drucker abgeschaltet.');
  assert.equal(v.wiki, null);
  assert.equal(v.raw, 'Heater extruder not heating at expected rate');
  assert.ok(v.steps.length >= 2);
  assert.equal(heaterName(tr(de), 'extruder1'), 'Düse 2');
  assert.equal(heaterName(tr(en), 'heater_bed'), 'The heatbed');
  assert.equal(heaterName(tr(en), 'chamber'), 'chamber');
});

test('unknown message: nothing to explain (raw text as before)', () => {
  assert.equal(reportView(tr(de), [{ kind: 'unknown', raw: 'Something odd' }]), null);
  assert.equal(reportView(tr(de), []), null);
  assert.equal(reportView(tr(de), undefined), null);
  assert.equal(codeText('0300_8009'), '0300-8009');
});

test('every topic and Klipper key has texts in de and en, and matches the backend', () => {
  for (const d of [de, en]) {
    for (const k of TOPICS) assert.ok(d.report.topic[k]?.s1, `topic ${k}`);
    for (const k of KLIPPER) assert.ok(d.report.klipper[k]?.text && d.report.klipper[k]?.s1, `klipper ${k}`);
  }
  for (const k of KLIPPER) assert.ok(new RegExp(`\\(\\s*"${k}"`).test(backend), `backend knows ${k}`);
  for (const k of TOPICS) assert.ok(backend.includes(`"${k}"`), `backend topic ${k}`);
  assert.deepEqual(Object.keys(de.report).sort(), Object.keys(en.report).sort());
});
