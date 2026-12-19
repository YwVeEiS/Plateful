// Account settings: this file's constant matches the server's schema (settings.schema.json, checked against
// backend/app/settings_schema.py by tests/test_settings_schema.py), and every key the code uses exists.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import {
  SETTING_DEFAULTS,
  SETTING_KEYS,
  SETTING_CHOICES,
  PRECHECK_HIDDEN_MAX,
  PRECHECK_ID_MAX,
  checkKey,
  settingOf,
} from './settings.js';

const here = new URL('.', import.meta.url).pathname;
const schema = JSON.parse(readFileSync(join(here, 'settings.schema.json'), 'utf8'));

test('defaults match the server schema', () => {
  assert.deepEqual(SETTING_DEFAULTS, schema.defaults);
  assert.deepEqual(SETTING_KEYS, Object.keys(schema.defaults)); // same order too
});

test('choices and limits match the server schema', () => {
  assert.deepEqual(SETTING_CHOICES, schema.choices);
  assert.deepEqual({ precheck_hidden_max: PRECHECK_HIDDEN_MAX, precheck_id_max: PRECHECK_ID_MAX }, schema.limits);
  for (const [k, values] of Object.entries(SETTING_CHOICES)) assert.ok(values.includes(SETTING_DEFAULTS[k]), k);
});

test('settingOf: value, default for missing, unknown key throws', () => {
  assert.equal(settingOf({ theme: 'dark' }, 'theme'), 'dark');
  assert.equal(settingOf({}, 'precheck'), true);
  assert.equal(settingOf(null, 'expert'), false);
  assert.equal(settingOf({ expert: false }, 'expert'), false);
  assert.deepEqual(settingOf(undefined, 'precheck_hidden'), []);
  assert.throws(() => settingOf({}, 'firstlayer'), /unknown account setting/);
  assert.throws(() => checkKey('toString'), /unknown account setting/);
  assert.equal(checkKey('first_layer'), 'first_layer');
});

test('defaults are frozen', () => {
  assert.throws(() => {
    SETTING_DEFAULTS.theme = 'dark';
  });
  assert.throws(() => SETTING_DEFAULTS.precheck_hidden.push('x'));
});

function sources(dir) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) out.push(...sources(p));
    else if (/\.(js|svelte)$/.test(name) && !name.endsWith('.test.js')) out.push(p);
  }
  return out;
}

test('every key passed to setSetting/setting/settingOf in the code is an account setting', () => {
  const src = join(here, '..');
  const re = /\b(?:setSetting|setting)\(\s*'([^']+)'|\bsettingOf\([^,()]*,\s*'([^']+)'/g;
  const used = new Set();
  for (const file of sources(src)) {
    for (const m of readFileSync(file, 'utf8').matchAll(re)) used.add(m[1] ?? m[2]);
  }
  assert.ok(used.size >= 6, `found only ${[...used]}`); // the scan itself works
  for (const k of used) assert.ok(SETTING_KEYS.includes(k), `unknown account setting in the code: ${k}`);
});
