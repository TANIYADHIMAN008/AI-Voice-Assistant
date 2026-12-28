// Plays the reply's audio chunks one after another (one chunk per sentence), starting with the
// first as soon as it arrives. The browser pieces are injectable so this can be tested in Node.

export class AudioQueue {
  constructor({ createAudio = (url) => new Audio(url),
                createUrl = (blob) => URL.createObjectURL(blob),
                revokeUrl = (url) => URL.revokeObjectURL(url),
                onChange = () => {} } = {}) {
    this._createAudio = createAudio;
    this._createUrl = createUrl;
    this._revokeUrl = revokeUrl;
    this.onChange = onChange;
    this.queue = [];
    this.current = null;
    this.muted = false;            // true after the user interrupted: late chunks of the old reply are dropped
  }

  get playing() {
    return this.current !== null || this.queue.length > 0;
  }

  enqueue(bytes, mime = 'audio/mpeg') {
    if (this.muted) return;
    this.queue.push(this._createUrl(new Blob([bytes], { type: mime })));
    this._playNext();
    this.onChange();
  }

  _playNext() {
    if (this.current || this.queue.length === 0) return;
    const url = this.queue.shift();
    const audio = this._createAudio(url);
    this.current = { audio, url };
    const finish = () => {
      if (!this.current || this.current.audio !== audio) return;    // already stopped
      this._revokeUrl(url);
      this.current = null;
      this._playNext();
      this.onChange();
    };
    audio.onended = finish;
    audio.onerror = finish;
    const started = audio.play();
    if (started && started.catch) started.catch(finish);            // e.g. the browser blocked autoplay
  }

  /** Stop talking right now (the user interrupted, or started a new conversation). */
  stop() {
    const current = this.current;
    this.current = null;
    this.queue.forEach((url) => this._revokeUrl(url));
    this.queue = [];
    if (current) {
      current.audio.onended = current.audio.onerror = null;
      current.audio.pause();
      this._revokeUrl(current.url);
    }
    this.onChange();
  }
}