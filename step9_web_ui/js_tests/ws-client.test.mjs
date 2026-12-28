import test from 'node:test';
import assert from 'node:assert/strict';
import { VoiceSocket, arrayBufferToBase64, base64ToBytes } from '../web_ui/static/ws-client.js';

class FakeWebSocket {
  static instances = [];
  constructor(url) { this.url = url; this.readyState = 0; this.sent = []; FakeWebSocket.instances.push(this); }
  send(data) { this.sent.push(JSON.parse(data)); }
  close() { this.readyState = 3; }
  // helpers the tests use to play the server's part
  open() { this.readyState = 1; this.onopen(); }
  receive(obj) { this.onmessage({ data: typeof obj === 'string' ? obj : JSON.stringify(obj) }); }
  drop(code = 1006) { this.readyState = 3; this.onclose({ code }); }
}

function setup(options = {}) {
  FakeWebSocket.instances = [];
  const events = [];
  const timers = [];
  const socket = new VoiceSocket('ws://x/ws', {
    WebSocketImpl: FakeWebSocket, onEvent: (e) => events.push(e),
    setTimer: (fn, ms) => { timers.push({ fn, ms }); return timers.length; }, clearTimer: (id) => { timers[id - 1].cleared = true; },
    ...options });
  const ws = () => FakeWebSocket.instances.at(-1);
  const states = () => events.filter((e) => e.type === 'connection').map((e) => e.state);
  return { socket, events, timers, ws, states };
}

test('base64 helpers round-trip, even for large buffers', () => {
  const big = new Uint8Array(300000).map((_, i) => i % 251);
  assert.deepEqual(base64ToBytes(arrayBufferToBase64(big.buffer)), big);
  assert.equal(arrayBufferToBase64(new TextEncoder().encode('hello').buffer), 'aGVsbG8=');
});

test('connecting, ready, then messages can be sent', () => {
  const { socket, ws, states } = setup();
  socket.connect();
  assert.equal(ws().url, 'ws://x/ws');
  ws().open();
  assert.equal(socket.isReady, false);                          // not before the server says ready
  assert.equal(socket.sendText('hi'), false);
  assert.deepEqual(ws().sent, []);
  ws().receive({ type: 'ready' });
  assert.equal(socket.isReady, true);
  assert.equal(socket.sendText('hi', { sessionId: 's1' }), true);
  assert.equal(socket.sendText('quiet', { speak: false }), true);
  assert.deepEqual(ws().sent, [{ type: 'text', text: 'hi', session_id: 's1', speak: true },
                               { type: 'text', text: 'quiet', speak: false }]);
  assert.deepEqual(states(), ['connecting', 'open']);
});

test('audio is sent as base64 JSON with language and mime', () => {
  const { socket, ws } = setup();
  socket.connect(); ws().open(); ws().receive({ type: 'ready' });
  socket.sendAudio(new TextEncoder().encode('abc').buffer, { mime: 'audio/webm', language: 'hi', sessionId: 'x' });
  assert.deepEqual(ws().sent[0], { type: 'audio', data: 'YWJj', mime: 'audio/webm', language: 'hi', session_id: 'x', speak: true });
  socket.reset('x');
  assert.deepEqual(ws().sent[1], { type: 'reset', session_id: 'x' });
});

test('the API key is the first message', () => {
  const { socket, ws } = setup({ apiKey: 'secret' });
  socket.connect(); ws().open();
  assert.deepEqual(ws().sent, [{ type: 'auth', api_key: 'secret' }]);
});

test('server events are passed on; broken frames are ignored', () => {
  const { socket, ws, events } = setup();
  socket.connect(); ws().open();
  ws().receive('not json');
  ws().receive({ type: 'ready' });
  ws().receive({ type: 'reply', text: 'Paris.' });
  assert.deepEqual(events.map((e) => e.type), ['connection', 'connection', 'ready', 'reply']);
});

test('reconnects with growing delays, and starts over after a successful connection', () => {
  const { socket, ws, timers, states } = setup({ maxBackoffMs: 3000 });
  socket.connect(); ws().open(); ws().receive({ type: 'ready' });
  ws().drop();
  assert.deepEqual(timers.map((t) => t.ms), [500]);
  timers[0].fn();                                               // the timer fires: a new socket is created
  assert.equal(FakeWebSocket.instances.length, 2);
  ws().drop();
  timers[1].fn(); ws().drop(); timers[2].fn(); ws().drop(); timers[3].fn(); ws().drop();
  assert.deepEqual(timers.map((t) => t.ms), [500, 1000, 2000, 3000, 3000]);       // capped
  timers.at(-1).fn(); ws().open(); ws().receive({ type: 'ready' }); ws().drop();
  assert.equal(timers.at(-1).ms, 500);                                              // reset after success
  assert.ok(states().includes('reconnecting'));
});

test('no reconnect after a wrong key, a refused origin, or a deliberate close', () => {
  for (const code of [4401, 4403]) {
    const { socket, ws, timers } = setup();
    socket.connect(); ws().open(); ws().drop(code);
    assert.equal(timers.length, 0);
  }
  const wrongKey = setup({ apiKey: 'bad' });
  wrongKey.socket.connect(); wrongKey.ws().open();
  wrongKey.ws().receive({ type: 'error', code: 'unauthorized' });
  wrongKey.ws().drop(1006);
  assert.equal(wrongKey.timers.length, 0);

  const manual = setup();
  manual.socket.connect(); manual.ws().open(); manual.ws().receive({ type: 'ready' });
  manual.socket.close();
  manual.ws().drop(1000);
  assert.equal(manual.timers.length, 0);
});

test('closing while a reconnect is waiting cancels it', () => {
  const { socket, ws, timers } = setup();
  socket.connect(); ws().open(); ws().drop();
  socket.close();
  assert.equal(timers[0].cleared, true);
});