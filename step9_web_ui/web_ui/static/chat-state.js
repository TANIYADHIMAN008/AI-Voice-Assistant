// What the page shows, as plain data. Server events go in through apply(); the page renders the result.
// No DOM code in here, so it can be tested with plain Node.

export const NO_SPEECH_TEXT = "I couldn't hear any speech. Try again, a little closer to the microphone.";

export class ChatState {
  constructor() {
    this.clear();
  }

  clear() {
    this.messages = [];
    this.stage = 'idle';          // idle | recording | sending | transcribing | thinking | speaking
    this.busy = false;            // a request is in flight
    this.sessionId = null;
    this.server = null;           // what the server said in its "ready" event
    this._nextId = 0;
  }

  _push(message) {
    const item = { id: ++this._nextId, ...message };
    this.messages.push(item);
    return item;
  }

  _pending() {
    for (let i = this.messages.length - 1; i >= 0; i--) {
      if (this.messages[i].role === 'user' && this.messages[i].pending) return this.messages[i];
    }
    return null;
  }

  /** A typed message: shown right away, the server just answers it. */
  addUser(text) {
    this.busy = true;
    this.stage = 'sending';
    return this._push({ role: 'user', text, pending: false });
  }

  /** The microphone opened: an empty bubble that fills with live captions, then the real transcript. */
  beginAudioTurn() {
    this.busy = true;
    this.stage = 'recording';
    return this._push({ role: 'user', text: '', pending: true, preview: false });
  }

  /** Live captions while speaking (from the browser, only a preview). */
  setPreview(text) {
    const pending = this._pending();
    if (pending) {
      pending.text = text;
      pending.preview = true;
    }
  }

  /** The recording was sent to the server. */
  markSent(stage = 'transcribing') {
    this.stage = stage;
  }

  /** Remove the unfinished bubble (nothing was said / could not send). */
  cancelPending() {
    const pending = this._pending();
    if (pending) this.messages = this.messages.filter((m) => m !== pending);
    this.busy = false;
    this.stage = 'idle';
  }

  addNotice(text, role = 'info') {
    return this._push({ role, text });
  }

  apply(event) {
    switch (event.type) {
      case 'ready':
        this.server = event;
        break;
      case 'status':
        this.stage = event.stage;
        this.busy = true;
        break;
      case 'transcript': {
        const pending = this._pending();
        if (pending) {
          pending.text = event.text;
          pending.pending = false;
          pending.preview = false;
        } else {
          this._push({ role: 'user', text: event.text, pending: false });
        }
        break;
      }
      case 'reply':
        this.sessionId = event.session_id;
        this._push({ role: 'assistant', text: event.text, action: event.action || 'none', llmMs: event.llm_ms });
        break;
      case 'done': {
        this.busy = false;
        this.stage = 'idle';
        const last = [...this.messages].reverse().find((m) => m.role === 'assistant');
        if (last && !last.timings) last.timings = event.timings;
        break;
      }
      case 'error': {
        const pending = this._pending();
        if (pending) this.messages = this.messages.filter((m) => m !== pending);
        this.busy = false;
        this.stage = 'idle';
        this._push({ role: 'error', code: event.code,
                     text: event.code === 'no_speech_recognized' ? NO_SPEECH_TEXT : event.message });
        break;
      }
      case 'reset_done': {
        const server = this.server;
        this.clear();
        this.server = server;
        break;
      }
      default:
        break;                    // 'audio', 'pong', 'connection' are handled elsewhere
    }
    return this;
  }
}