import test from 'node:test';
import assert from 'node:assert/strict';
import { AudioQueue } from '../web_ui/static/audio-queue.js';

function setup(playImpl = () => Promise.resolve()) {
  const created = [], revoked = [];
  let counter = 0;
  const queue = new AudioQueue({
    createUrl: () => `blob:${++counter}`,
    revokeUrl: (url) => revoked.push(url),
    createAudio: (url) => {
      const audio = { url, played: false, paused: false, play() { audio.played = true; return playImpl(audio); },
                      pause() { audio.paused = true; } };
      created.push(audio);
      return audio;
    },
  });
  return { queue, created, revoked };
}

test('chunks play one after another, the first immediately', () => {
  const { queue, created, revoked } = setup();
  queue.enqueue(new Uint8Array([1]));
  queue.enqueue(new Uint8Array([2]));
  assert.equal(created.length, 1);                              // second waits for the first
  assert.equal(created[0].played, true);
  assert.equal(queue.playing, true);
  created[0].onended();
  assert.equal(created.length, 2);
  assert.deepEqual(revoked, ['blob:1']);
  created[1].onended();
  assert.equal(queue.playing, false);
  assert.deepEqual(revoked, ['blob:1', 'blob:2']);
});

test('stop() silences everything, including chunks still waiting', () => {
  const { queue, created, revoked } = setup();
  queue.enqueue(new Uint8Array([1]));
  queue.enqueue(new Uint8Array([2]));
  queue.stop();
  assert.equal(created[0].paused, true);
  assert.equal(queue.playing, false);
  assert.deepEqual(revoked.sort(), ['blob:1', 'blob:2']);
  created[0].onended?.();                                       // a late event must not start anything
  assert.equal(created.length, 1);
});

test('muted: late chunks of an interrupted reply are dropped', () => {
  const { queue, created } = setup();
  queue.muted = true;
  queue.enqueue(new Uint8Array([1]));
  assert.equal(created.length, 0);
  queue.muted = false;
  queue.enqueue(new Uint8Array([2]));
  assert.equal(created.length, 1);
});

test('if the browser blocks playback the queue moves on instead of hanging', async () => {
  const { queue, created } = setup(() => Promise.reject(new Error('NotAllowedError')));
  queue.enqueue(new Uint8Array([1]));
  queue.enqueue(new Uint8Array([2]));
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(created.length, 2);
});

test('onChange fires when playback starts and ends', () => {
  const changes = [];
  const { queue, created } = setup();
  queue.onChange = () => changes.push(queue.playing);
  queue.enqueue(new Uint8Array([1]));
  created[0].onended();
  assert.equal(changes.at(0), true);
  assert.equal(changes.at(-1), false);
});