import test from 'node:test';
import assert from 'node:assert/strict';
import { SilenceDetector } from '../web_ui/static/vad.js';

test('keeps recording while the person talks', () => {
  const vad = new SilenceDetector();
  vad.start(0);
  for (let t = 0; t < 5000; t += 50) assert.equal(vad.feed(0.1, t), 'continue');
});

test('stops 1.4 s after the last word', () => {
  const vad = new SilenceDetector();
  vad.start(0);
  assert.equal(vad.feed(0.1, 1000), 'continue');
  assert.equal(vad.feed(0.001, 2000), 'continue');           // 1.0 s of silence so far
  assert.equal(vad.feed(0.001, 2399), 'continue');
  assert.equal(vad.feed(0.001, 2400), 'stop_silence');
});

test('a short pause between words does not stop it', () => {
  const vad = new SilenceDetector();
  vad.start(0);
  vad.feed(0.1, 1000);
  assert.equal(vad.feed(0.001, 2000), 'continue');
  assert.equal(vad.feed(0.1, 2100), 'continue');             // talking again resets the silence timer
  assert.equal(vad.feed(0.001, 3400), 'continue');
});

test('gives up if nothing is said for 6 s', () => {
  const vad = new SilenceDetector();
  vad.start(1000);
  assert.equal(vad.feed(0.005, 6999), 'continue');
  assert.equal(vad.feed(0.005, 7000), 'stop_no_speech');
});

test('never records longer than the limit', () => {
  const vad = new SilenceDetector({ maxMs: 10000 });
  vad.start(0);
  assert.equal(vad.feed(0.2, 9999), 'continue');
  assert.equal(vad.feed(0.2, 10000), 'stop_max');
});

test('auto-stop can be switched off but the limit stays', () => {
  const vad = new SilenceDetector({ silenceMs: Infinity, noSpeechMs: Infinity, maxMs: 5000 });
  vad.start(0);
  vad.feed(0.1, 100);
  assert.equal(vad.feed(0.0, 4000), 'continue');
  assert.equal(vad.feed(0.0, 5000), 'stop_max');
});