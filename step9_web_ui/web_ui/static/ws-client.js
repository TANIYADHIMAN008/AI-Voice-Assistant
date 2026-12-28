// WebSocket client for the assistant. No DOM code in here, so it can be tested with plain Node.
//
// Protocol (all JSON text frames, audio is base64): see web_ui/ws.py.

export function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  const STEP = 0x8000;                       // convert in slices: one big apply() would overflow the call stack
  for (let i = 0; i < bytes.length; i += STEP) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + STEP));
  }
  return btoa(binary);
}

export function base64ToBytes(base64) {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

const OPEN = 1;                              // WebSocket.OPEN
const FATAL_CLOSE_CODES = [4401, 4403];      // wrong API key / origin refused: reconnecting cannot help

/**
 * Keeps one WebSocket connection alive.
 * Every server message is passed to onEvent(event). The socket itself reports
 * {type: 'connection', state: 'connecting' | 'open' | 'closed' | 'reconnecting'}.
 */
export class VoiceSocket {
  constructor(url, options = {}) {
    this.url = url;
    this.apiKey = options.apiKey || null;
    this.onEvent = options.onEvent || (() => {});
    this.WebSocketImpl = options.WebSocketImpl || globalThis.WebSocket;
    this.setTimer = options.setTimer || ((fn, ms) => setTimeout(fn, ms));
    this.clearTimer = options.clearTimer || ((id) => clearTimeout(id));
    this.maxBackoffMs = options.maxBackoffMs ?? 8000;
    this.ws = null;
    this.ready = false;
    this.attempt = 0;
    this.closedByUser = false;
    this.fatal = false;
    this.timer = null;
  }

  get isReady() {
    return this.ready && this.ws !== null && this.ws.readyState === OPEN;
  }

  connect() {
    this.closedByUser = false;
    this._emit({ type: 'connection', state: 'connecting' });
    const ws = new this.WebSocketImpl(this.url);
    this.ws = ws;
    ws.onopen = () => {
      // Browsers cannot add headers to a WebSocket, so the key travels as the first message.
      if (this.apiKey) ws.send(JSON.stringify({ type: 'auth', api_key: this.apiKey }));
    };
    ws.onmessage = (message) => {
      let event;
      try { event = JSON.parse(message.data); } catch { return; }
      if (event.type === 'ready') {
        this.ready = true;
        this.attempt = 0;
        this._emit({ type: 'connection', state: 'open' });
      } else if (event.type === 'error' && event.code === 'unauthorized') {
        this.fatal = true;
      }
      this.onEvent(event);
    };
    ws.onerror = () => {};                   // a close event always follows
    ws.onclose = (event) => {
      this.ready = false;
      this._emit({ type: 'connection', state: 'closed', code: event.code });
      if (!this.closedByUser && !this.fatal && !FATAL_CLOSE_CODES.includes(event.code)) this._scheduleReconnect();
    };
  }

  _scheduleReconnect() {
    const delay = Math.min(this.maxBackoffMs, 500 * 2 ** this.attempt);
    this.attempt += 1;
    this._emit({ type: 'connection', state: 'reconnecting', inMs: delay });
    this.timer = this.setTimer(() => this.connect(), delay);
  }

  _emit(event) {
    this.onEvent(event);
  }

  /** Returns false (and sends nothing) if the connection is not ready. */
  send(message) {
    if (!this.isReady) return false;
    this.ws.send(JSON.stringify(message));
    return true;
  }

  sendText(text, { sessionId, speak = true } = {}) {
    return this.send({ type: 'text', text, session_id: sessionId || undefined, speak });
  }

  sendAudio(buffer, { mime, language = 'en', sessionId, speak = true } = {}) {
    return this.send({ type: 'audio', data: arrayBufferToBase64(buffer), mime, language,
                       session_id: sessionId || undefined, speak });
  }

  reset(sessionId) {
    return this.send({ type: 'reset', session_id: sessionId || undefined });
  }

  close() {
    this.closedByUser = true;
    if (this.timer !== null) this.clearTimer(this.timer);
    this.timer = null;
    if (this.ws) this.ws.close();
  }
}