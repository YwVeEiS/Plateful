import { test } from 'node:test';
import assert from 'node:assert/strict';
import { sliceWithReuse } from './devicereuse.js';

const resp = (body, ok = true) => ({ ok, blob: async () => new Blob([body]) });

function setup(answers) {
  const fetched = [];
  const sent = [];
  const fetchJob = async (lean) => {
    fetched.push(lean ? 'lean' : 'full');
    return resp(lean ? 'L' : 'FULLPACKAGE');
  };
  const run = async (blob) => {
    sent.push(blob.size);
    return answers.shift();
  };
  return { fetched, sent, fetchJob, run };
}

test('cache hit: only the lean package is fetched', async () => {
  const s = setup([{ blob: 'result' }]);
  const stats = {};
  const r = await sliceWithReuse(s.fetchJob, s.run, stats);
  assert.equal(r.blob, 'result');
  assert.deepEqual(s.fetched, ['lean']);
  assert.deepEqual(stats, { lean: 1 });
});

test('cache miss or older app: the full package follows', async () => {
  for (const code of ['device_cache_miss', 'device_zip_invalid']) {
    const s = setup([{ code }, { blob: 'result' }]);
    const stats = {};
    const r = await sliceWithReuse(s.fetchJob, s.run, stats);
    assert.equal(r.blob, 'result');
    assert.deepEqual(s.fetched, ['lean', 'full']);
    assert.deepEqual(s.sent, [1, 11]);
    assert.deepEqual(stats, { lean: 1, full: 11 });
  }
});

test('a real slicing error is not repeated with the full package', async () => {
  const s = setup([{ code: 'slice_failed', detail: 'x' }]);
  const r = await sliceWithReuse(s.fetchJob, s.run);
  assert.equal(r.code, 'slice_failed');
  assert.deepEqual(s.fetched, ['lean']);
});

test('job no longer waiting', async () => {
  const r = await sliceWithReuse(
    async () => resp('', false),
    async () => assert.fail(),
  );
  assert.equal(r, null);
});
