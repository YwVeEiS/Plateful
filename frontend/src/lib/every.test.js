import { test, mock } from 'node:test';
import assert from 'node:assert/strict';
import { every } from './every.js';

function fakeDoc(state = 'visible') {
  const fns = new Set();
  return {
    visibilityState: state,
    addEventListener: (_, fn) => fns.add(fn),
    removeEventListener: (_, fn) => fns.delete(fn),
    set(s) {
      this.visibilityState = s;
      for (const fn of fns) fn();
    },
    listeners: fns,
  };
}

test('runs right away and then every ms', () => {
  mock.timers.enable({ apis: ['setInterval'] });
  const doc = fakeDoc();
  let n = 0;
  const stop = every(() => n++, 1000, { doc });
  assert.equal(n, 1);
  mock.timers.tick(3000);
  assert.equal(n, 4);
  stop();
  mock.timers.tick(5000);
  assert.equal(n, 4);
  assert.equal(doc.listeners.size, 0);
  mock.timers.reset();
});

test('rests while hidden and loads at once on coming back', () => {
  mock.timers.enable({ apis: ['setInterval'] });
  const doc = fakeDoc();
  let n = 0;
  const stop = every(() => n++, 1000, { doc });
  doc.set('hidden');
  mock.timers.tick(10000);
  assert.equal(n, 1);
  doc.set('visible');
  assert.equal(n, 2);
  mock.timers.tick(1000);
  assert.equal(n, 3);
  doc.set('visible'); // a second "visible" does not start a second timer
  mock.timers.tick(1000);
  assert.equal(n, 4);
  stop();
  mock.timers.reset();
});

test('started hidden: nothing until visible', () => {
  mock.timers.enable({ apis: ['setInterval'] });
  const doc = fakeDoc('hidden');
  let n = 0;
  const stop = every(() => n++, 1000, { doc });
  mock.timers.tick(5000);
  assert.equal(n, 0);
  doc.set('visible');
  assert.equal(n, 1);
  stop();
  mock.timers.reset();
});

test('a failing fn does not stop it', async () => {
  mock.timers.enable({ apis: ['setInterval'] });
  const doc = fakeDoc();
  let n = 0;
  const stop = every(
    () => {
      n++;
      if (n === 1) throw new Error('x');
      return Promise.reject(new Error('y'));
    },
    1000,
    { doc },
  );
  mock.timers.tick(2000);
  assert.equal(n, 3);
  stop();
  mock.timers.reset();
});
