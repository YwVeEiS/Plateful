import { test } from 'node:test';
import assert from 'node:assert/strict';
import { MultipartReader, pickFps, backoff, readStream, FPS_FAST, FPS_SAVE } from './camstream.js';

const enc = new TextEncoder();
const frame = (n, size = 40) => new Uint8Array([0xff, 0xd8, ...new Array(size).fill(n), 0xff, 0xd9]);

// as the relay sends it: boundary first, the boundary right after each frame
function body(frames) {
  const parts = [enc.encode('--frame\r\n')];
  for (const f of frames) {
    parts.push(enc.encode(`Content-Type: image/jpeg\r\nContent-Length: ${f.length}\r\n\r\n`), f);
    parts.push(enc.encode('\r\n--frame\r\n'));
  }
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) out.set(p, (at += p.length) - p.length);
  return out;
}

test('cuts frames out of the multipart body in any chunks', () => {
  const frames = [frame(1), frame(2, 300), frame(3, 0)];
  const data = body(frames);
  for (const size of [1, 2, 5, 17, 100, data.length]) {
    const r = new MultipartReader();
    const got = [];
    for (let i = 0; i < data.length; i += size) got.push(...r.push(data.subarray(i, i + size)));
    assert.deepEqual(
      got.map((f) => [...f]),
      frames.map((f) => [...f]),
      `chunk ${size}`,
    );
  }
});

test('a frame is out as soon as its last byte is there (no wait for the next boundary)', () => {
  const r = new MultipartReader();
  const f = frame(7);
  assert.equal(r.push(enc.encode(`--frame\r\nContent-Length: ${f.length}\r\n\r\n`)).length, 0);
  assert.equal(r.push(f).length, 1);
});

test('skips a part that is too big', () => {
  const r = new MultipartReader(10);
  const got = r.push(body([frame(1, 50)]));
  assert.equal(got.length, 0);
});

test('fewer frames on mobile data, slow networks and with save data', () => {
  assert.equal(pickFps({}), FPS_FAST);
  assert.equal(pickFps({ connection: { type: 'wifi', effectiveType: '4g' } }), FPS_FAST);
  assert.equal(pickFps({ connection: { type: 'cellular' } }), FPS_SAVE);
  assert.equal(pickFps({ connection: { saveData: true } }), FPS_SAVE);
  assert.equal(pickFps({ connection: { effectiveType: '3g' } }), FPS_SAVE);
  assert.ok(FPS_SAVE < FPS_FAST);
});

test('reconnect pause grows up to 30 s', () => {
  assert.deepEqual([0, 1, 2, 3].map(backoff), [1000, 2000, 4000, 8000]);
  assert.equal(backoff(20), 30000);
});

test('readStream hands over every frame and rejects a failed answer', async () => {
  const data = body([frame(1), frame(2)]);
  const fetchFn = async () => new Response(data, { status: 200 });
  const got = [];
  await readStream('/x', { fetchFn, onFrame: (f) => got.push(f[2]) });
  assert.deepEqual(got, [1, 2]);
  await assert.rejects(readStream('/x', { fetchFn: async () => new Response('', { status: 503 }), onFrame() {} }));
});
