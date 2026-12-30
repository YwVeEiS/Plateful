import { test } from 'node:test';
import assert from 'node:assert/strict';
import { browserSteps, platformOf, thingiverseSteps } from './sharehint.js';
import { dictionary } from './locales/node.js';

test('Plattform aus der Adresse der App', () => {
  assert.equal(platformOf('https://appassets.androidplatform.net'), 'android');
  assert.equal(platformOf('tauri://localhost'), 'desktop');
  assert.equal(platformOf('http://tauri.localhost'), 'desktop');
  assert.equal(platformOf('plateful://app'), 'ios');
  assert.equal(platformOf(null), null);
  assert.equal(platformOf('https://example.org'), null);
});

test('Android teilt die Datei, sonst ablegen', () => {
  assert.equal(thingiverseSteps('android').steps.at(-1), 'tv_step_share');
  assert.equal(thingiverseSteps('android').note, 'tv_note_share');
  for (const p of [null, 'desktop', 'ios']) {
    assert.equal(thingiverseSteps(p).steps.at(-1), 'tv_step_drop');
    assert.equal(thingiverseSteps(p).note, 'tv_note_drop');
  }
});

test('Snapmaker: in der Mac-App über „Open in Snapmaker Orca“, sonst herunterladen', () => {
  assert.equal(browserSteps('snapmaker', 'desktop').steps.at(-1), 'sm_step_orca');
  assert.deepEqual(browserSteps('snapmaker', 'android').steps.slice(-2), ['sm_step_download', 'tv_step_share']);
  assert.equal(browserSteps('snapmaker', 'android').note, 'sm_note_share');
  for (const p of [null, 'ios']) {
    assert.deepEqual(browserSteps('snapmaker', p).steps.slice(-2), ['sm_step_download', 'tv_step_drop']);
  }
  assert.equal(browserSteps('makeronline', 'android').steps.at(-1), 'tv_step_share');
  assert.equal(browserSteps('printables', 'android'), null);
});

test('alle Schritte haben Texte', async () => {
  for (const lang of ['de', 'en']) {
    const { link } = await dictionary(lang);
    for (const src of ['thingiverse', 'snapmaker', 'makeronline']) {
      for (const p of [null, 'android', 'desktop', 'ios']) {
        const { steps, note } = browserSteps(src, p);
        for (const k of [...steps, note]) assert.equal(typeof link[k], 'string', `${lang} ${src} ${k}`);
      }
    }
  }
});
