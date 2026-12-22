import { test, mock, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { createLiveConnection, PING_EVERY, DEAD_AFTER } from './liveconn.js';

// A WebSocket that only does what the test tells it to: open, answer, close, or nothing (half open).
class FakeSocket {
  static all = [];
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sent = [];
    this.closed = false;
    FakeSocket.all.push(this);
  }
  send(data) {
    this.sent.push(data);
  }
  close() {
    this.closed = true;
  }
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
  message(data) {
    this.onmessage?.({ data });
  }
  closeFromServer(code = 1006) {
    this.readyState = 3;
    this.onclose?.({ code });
  }
}

function setup() {
  const events = [];
  const conn = createLiveConnection({
    url: () => 'ws://test/ws',
    WebSocketImpl: FakeSocket,
    onOpen: () => events.push('open'),
    onMessage: (d) => events.push(d),
    onDown: () => events.push('down'),
  });
  return { conn, events, last: () => FakeSocket.all.at(-1) };
}

beforeEach(() => {
  FakeSocket.all = [];
  mock.timers.enable({ apis: ['setTimeout', 'setInterval', 'Date'] });
});
afterEach(() => mock.timers.reset());

test('pings while open and stays connected as long as answers come', () => {
  const { conn, events, last } = setup();
  conn.connect();
  last().open();
  for (let i = 0; i < 10; i++) {
    mock.timers.tick(PING_EVERY);
    assert.equal(last().sent.at(-1), 'ping');
    last().message('pong');
  }
  assert.equal(FakeSocket.all.length, 1);
  assert.deepEqual(events, ['open']); // pong is not passed on
  conn.disconnect();
});

test('a half-open socket (no close event, no answers) is dropped and a new one opened', () => {
  const { conn, events, last } = setup();
  conn.connect();
  const first = last();
  first.open();
  first.message('{"type":"hello"}');
  // Wi-Fi gone: the socket stays "open" but nothing arrives any more and onclose never fires
  mock.timers.tick(DEAD_AFTER + PING_EVERY);
  assert.ok(first.closed, 'the dead socket is closed');
  assert.ok(events.includes('down'));
  mock.timers.tick(1000); // first reconnect after 1 s
  assert.equal(FakeSocket.all.length, 2);
  const second = last();
  second.open();
  second.message('{"type":"hello"}');
  assert.deepEqual(events, ['open', '{"type":"hello"}', 'down', 'open', '{"type":"hello"}']);
  // a late close of the old socket changes nothing
  first.onclose?.({ code: 1006 });
  assert.equal(FakeSocket.all.length, 2);
  conn.disconnect();
});

test('a socket that never opens is given up as well', () => {
  const { conn, last } = setup();
  conn.connect();
  mock.timers.tick(DEAD_AFTER + PING_EVERY);
  assert.ok(FakeSocket.all[0].closed);
  assert.deepEqual(FakeSocket.all[0].sent, []); // no ping before it is open
  mock.timers.tick(1000);
  assert.equal(FakeSocket.all.length, 2);
  last().open();
  conn.disconnect();
});

test('reconnects with a growing pause while the server is unreachable, capped at 15 s', () => {
  const { conn, last } = setup();
  conn.connect();
  const waits = [];
  for (let i = 0; i < 6; i++) {
    const n = FakeSocket.all.length;
    last().closeFromServer();
    let t = 0;
    while (FakeSocket.all.length === n) {
      mock.timers.tick(500);
      t += 500;
    }
    waits.push(t);
  }
  assert.deepEqual(waits, [1000, 2000, 4000, 8000, 15000, 15000]);
  last().open(); // connected again: the pause starts small again
  last().closeFromServer();
  mock.timers.tick(1000);
  assert.equal(FakeSocket.all.length, 8);
  conn.disconnect();
});

test('"online" renews a socket that looks open right away', () => {
  const { conn, last } = setup();
  conn.connect();
  const first = last();
  first.open();
  conn.renew();
  assert.ok(first.closed);
  assert.equal(FakeSocket.all.length, 2);
  // the retry timer of the dropped socket doesn't open a third one
  mock.timers.tick(20000);
  assert.equal(FakeSocket.all.length, 2);
  conn.disconnect();
});

test('resume connects at once only when there is no socket', () => {
  const { conn, last } = setup();
  conn.connect();
  last().open();
  conn.resume();
  assert.equal(FakeSocket.all.length, 1);
  last().closeFromServer();
  conn.resume(); // instead of waiting 1 s
  assert.equal(FakeSocket.all.length, 2);
  mock.timers.tick(5000);
  assert.equal(FakeSocket.all.length, 2);
  conn.disconnect();
});

test('signed out (4401) or disconnected: no reconnect', () => {
  const { conn, last } = setup();
  conn.connect();
  last().closeFromServer(4401);
  mock.timers.tick(60000);
  assert.equal(FakeSocket.all.length, 1);
  conn.connect();
  last().open();
  conn.disconnect();
  assert.ok(last().closed);
  mock.timers.tick(60000);
  conn.renew();
  conn.resume();
  assert.equal(FakeSocket.all.length, 2);
});
