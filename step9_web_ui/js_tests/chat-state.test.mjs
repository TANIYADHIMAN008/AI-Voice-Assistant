import test from 'node:test';
import assert from 'node:assert/strict';
import { ChatState, NO_SPEECH_TEXT } from '../web_ui/static/chat-state.js';

const reply = { type: 'reply', text: 'Paris.', action: 'none', session_id: 's1', llm_ms: 900 };

test('typed turn: bubble, thinking, reply, speaking, done with timings', () => {
  const state = new ChatState();
  state.addUser('capital of France?');
  assert.equal(state.busy, true);
  state.apply({ type: 'status', stage: 'thinking' }).apply(reply).apply({ type: 'status', stage: 'speaking' });
  assert.equal(state.stage, 'speaking');
  assert.deepEqual(state.messages.map((m) => [m.role, m.text]), [['user', 'capital of France?'], ['assistant', 'Paris.']]);
  assert.equal(state.sessionId, 's1');
  state.apply({ type: 'done', timings: { total_ms: 2000 } });
  assert.equal(state.busy, false);
  assert.equal(state.stage, 'idle');
  assert.deepEqual(state.messages[1].timings, { total_ms: 2000 });
});

test('audio turn: live caption preview is replaced by the real transcript', () => {
  const state = new ChatState();
  state.beginAudioTurn();
  assert.equal(state.stage, 'recording');
  assert.equal(state.messages[0].pending, true);
  state.setPreview('what is the wea');
  assert.deepEqual([state.messages[0].text, state.messages[0].preview], ['what is the wea', true]);
  state.markSent();
  state.apply({ type: 'status', stage: 'transcribing' });
  state.apply({ type: 'transcript', text: 'What is the weather in Mumbai?' });
  assert.equal(state.messages.length, 1);
  assert.deepEqual([state.messages[0].text, state.messages[0].pending, state.messages[0].preview],
                   ['What is the weather in Mumbai?', false, false]);
  state.apply({ ...reply, action: 'get_weather' });
  assert.equal(state.messages[1].action, 'get_weather');
});

test('a transcript with no waiting bubble still appears', () => {
  const state = new ChatState().apply({ type: 'transcript', text: 'hello' });
  assert.deepEqual(state.messages.map((m) => [m.role, m.text]), [['user', 'hello']]);
});

test('no speech: the empty bubble disappears and a friendly note appears', () => {
  const state = new ChatState();
  state.beginAudioTurn();
  state.apply({ type: 'error', code: 'no_speech_recognized', message: 'technical text' });
  assert.deepEqual(state.messages.map((m) => [m.role, m.text]), [['error', NO_SPEECH_TEXT]]);
  assert.equal(state.busy, false);
});

test('other errors show the server message', () => {
  const state = new ChatState();
  state.addUser('hi');
  state.apply({ type: 'error', code: 'n8n_unreachable', message: 'Cannot reach n8n' });
  assert.equal(state.messages.at(-1).text, 'Cannot reach n8n');
  assert.equal(state.messages[0].text, 'hi');            // the typed question stays
  assert.equal(state.busy, false);
});

test('a voice failure keeps the reply and the turn still finishes', () => {
  const state = new ChatState();
  state.addUser('hi');
  state.apply(reply).apply({ type: 'error', code: 'tts_error', message: 'no voice' }).apply({ type: 'done', timings: {} });
  assert.deepEqual(state.messages.map((m) => m.role), ['user', 'assistant', 'error']);
  assert.equal(state.busy, false);
});

test('cancelPending removes only the unfinished bubble', () => {
  const state = new ChatState();
  state.addUser('first');
  state.beginAudioTurn();
  state.cancelPending();
  assert.deepEqual(state.messages.map((m) => m.text), ['first']);
  assert.equal(state.stage, 'idle');
});

test('reset clears the conversation but remembers the server info', () => {
  const state = new ChatState();
  state.apply({ type: 'ready', chat_engine: 'n8n' });
  state.addUser('hi');
  state.apply(reply).apply({ type: 'reset_done' });
  assert.deepEqual([state.messages.length, state.sessionId, state.server.chat_engine], [0, null, 'n8n']);
});

test('message ids are unique and increasing', () => {
  const state = new ChatState();
  state.addUser('a');
  state.apply(reply);
  state.addNotice('note');
  assert.deepEqual(state.messages.map((m) => m.id), [1, 2, 3]);
});