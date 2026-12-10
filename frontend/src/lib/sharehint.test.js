import { test } from 'node:test';
import assert from 'node:assert/strict';
import { platformOf, thingiverseSteps } from './sharehint.js';
import de from './locales/de.js';
import share from './locales/de/share.js';
import { mergeAreas } from './locales/merge.js';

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

test('alle Schritte haben Texte', () => {
  const link = mergeAreas(de, { share }).link;
  for (const p of [null, 'android', 'desktop', 'ios']) {
    const { steps, note } = thingiverseSteps(p);
    for (const k of [...steps, note]) assert.equal(typeof link[k], 'string', k);
  }
});
