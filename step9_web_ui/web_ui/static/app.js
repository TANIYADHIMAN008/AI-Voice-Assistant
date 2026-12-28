// The page: connects the buttons and the screen to the DOM-free modules.
import { VoiceSocket, base64ToBytes } from './ws-client.js';
import { ChatState } from './chat-state.js';
import { AudioQueue } from './audio-queue.js';
import { SilenceDetector } from './vad.js';

const $ = (id) => document.getElementById(id);
const els = {
  connection: $('connection'), banner: $('banner'), conversation: $('conversation'), mic: $('mic'), level: $('level'),
  status: $('status'), textForm: $('text-form'), textInput: $('text-input'), language: $('language'),
  speak: $('speak'), autostop: $('autostop'), captions: $('captions'), reset: $('reset'),
  keyForm: $('apikey-row'), key: $('apikey'),
};

const state = new ChatState();
const audioQueue = new AudioQueue({ onChange: () => render() });
let socket = null;
let config = null;
let connection = 'connecting';
let recording = null;                       // the active recording, or null

const STAGE_TEXT = { idle: 'Ready', sending: 'Sending…', transcribing: 'Transcribing…', thinking: 'Thinking…', speaking: 'Speaking…' };
const ROLE_NAME = { user: 'You', assistant: 'Assistant', error: 'Problem', info: 'Note' };

// ---------------------------------------------------------------- connection
const wsUrl = () => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`;

function connect(apiKey = null) {
  if (socket) socket.close();
  socket = new VoiceSocket(wsUrl(), { apiKey, onEvent });
  socket.connect();
}

function onEvent(event) {
  if (event.type === 'connection') {
    connection = event.state;
    if (event.state === 'closed') {
      audioQueue.muted = false;
      if (state.busy) state.apply({ type: 'error', code: 'connection_lost', message: 'Connection lost. Reconnecting…' });
    }
  } else {
    if (event.type === 'audio') audioQueue.enqueue(base64ToBytes(event.data), event.mime);
    if (event.type === 'done') audioQueue.muted = false;      // the interrupted reply is finished: listen to the next one
    state.apply(event);
  }
  render();
}

// ----------------------------------------------------------------- recording
function pickMime() {
  const wanted = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus'];
  return wanted.find((m) => window.MediaRecorder && MediaRecorder.isTypeSupported(m)) || '';
}

function micProblem(err) {
  if (err && err.name === 'NotAllowedError') return 'Microphone permission was denied. Allow it in the address bar and try again.';
  if (err && err.name === 'NotFoundError') return 'No microphone was found.';
  return `Could not open the microphone (${err && err.name ? err.name : 'unknown error'}).`;
}

/** The user wants to talk while the assistant is still speaking: stop it (and drop the rest of that reply). */
function interruptSpeech() {
  if (!audioQueue.playing) return;
  const replyStillArriving = state.busy;
  audioQueue.stop();
  if (replyStillArriving) audioQueue.muted = true;
}

function canStartTurn() {
  if (!socket || !socket.isReady) { state.addNotice('Not connected to the server yet.'); return false; }
  if (state.busy && state.stage !== 'speaking') { state.addNotice('Please wait for the answer first.'); return false; }
  return true;
}

async function startRecording() {
  if (!canStartTurn()) { render(); return; }
  interruptSpeech();
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  } catch (err) {
    state.addNotice(micProblem(err), 'error');
    render();
    return;
  }
  const mime = pickMime();
  const recorder = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
  const chunks = [];
  recorder.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };

  const ctx = new AudioContext();
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 1024;
  ctx.createMediaStreamSource(stream).connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  const maxMs = (config?.max_recording_seconds ?? 30) * 1000;
  const detector = els.autostop.checked
    ? new SilenceDetector({ maxMs })
    : new SilenceDetector({ silenceMs: Infinity, noSpeechMs: Infinity, maxMs });

  const session = { recorder, stream, ctx, chunks, raf: 0, discard: false, captions: startCaptions(),
                    mime: recorder.mimeType || mime || 'audio/webm' };
  recording = session;
  recorder.onstop = () => finishRecording(session);

  detector.start(performance.now());
  const tick = () => {
    if (recording !== session) return;
    analyser.getFloatTimeDomainData(samples);
    let sum = 0;
    for (const v of samples) sum += v * v;
    const rms = Math.sqrt(sum / samples.length);
    els.level.style.setProperty('--level', Math.min(1, rms * 8).toFixed(2));
    const verdict = detector.feed(rms, performance.now());
    if (verdict !== 'continue') { stopRecording(verdict === 'stop_no_speech'); return; }
    session.raf = requestAnimationFrame(tick);
  };

  recorder.start();
  state.beginAudioTurn();
  render();
  session.raf = requestAnimationFrame(tick);
}

function stopRecording(discard = false) {
  const session = recording;
  if (!session) return;
  recording = null;
  session.discard = discard;
  cancelAnimationFrame(session.raf);
  stopCaptions(session.captions);
  if (session.recorder.state !== 'inactive') session.recorder.stop();   // triggers finishRecording()
  session.stream.getTracks().forEach((t) => t.stop());
  session.ctx.close();
  els.level.style.setProperty('--level', 0);
  render();
}

async function finishRecording(session) {
  const blob = new Blob(session.chunks, { type: session.mime });
  if (session.discard || blob.size < 1000) {
    state.cancelPending();
    state.addNotice(session.discard ? 'I did not hear anything. Click the microphone and try again.' : 'The recording was empty.');
    render();
    return;
  }
  const sent = socket.sendAudio(await blob.arrayBuffer(), {
    mime: session.mime, language: els.language.value, sessionId: state.sessionId, speak: els.speak.checked });
  if (sent) {
    state.markSent('transcribing');
  } else {
    state.cancelPending();
    state.addNotice('Could not send the recording: the connection is down.', 'error');
  }
  render();
}

function toggleMic() {
  if (recording) stopRecording(false);
  else startRecording();
}

// ------------------------------------------- live captions (optional, Chrome/Edge)
function startCaptions() {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition || !els.captions.checked) return null;
  try {
    const recognition = new Recognition();
    recognition.lang = els.language.value === 'hi' ? 'hi-IN' : 'en-IN';
    recognition.interimResults = true;
    recognition.continuous = true;
    recognition.onresult = (event) => {
      let text = '';
      for (let i = 0; i < event.results.length; i++) text += event.results[i][0].transcript;
      state.setPreview(text);
      render();
    };
    recognition.onerror = () => {};          // captions are only a preview: never break the real flow
    recognition.start();
    return recognition;
  } catch {
    return null;
  }
}

function stopCaptions(recognition) {
  if (!recognition) return;
  try { recognition.stop(); } catch { /* already stopped */ }
}

// ---------------------------------------------------------------------- typing
els.textForm.addEventListener('submit', (event) => {
  event.preventDefault();
  const text = els.textInput.value.trim();
  if (!text) return;
  if (canStartTurn()) {
    interruptSpeech();
    state.addUser(text);
    socket.sendText(text, { sessionId: state.sessionId, speak: els.speak.checked });
    els.textInput.value = '';
  }
  render();
});

els.mic.addEventListener('click', toggleMic);
document.addEventListener('keydown', (event) => {
  const typing = ['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes(document.activeElement?.tagName);
  if (event.code === 'Space' && !typing) { event.preventDefault(); toggleMic(); }
});

els.reset.addEventListener('click', () => {
  stopRecording(true);
  audioQueue.stop();
  if (socket && socket.isReady) socket.reset(state.sessionId);
  else state.apply({ type: 'reset_done' });
  render();
});

els.keyForm.addEventListener('submit', (event) => {
  event.preventDefault();
  connect(els.key.value);
});

// ---------------------------------------------------------------------- screen
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;              // textContent, never innerHTML: replies are untrusted text
  return node;
}

function seconds(ms) {
  return `${(ms / 1000).toFixed(1)}s`;
}

function bubble(message) {
  const node = el('div', `msg ${message.role}${message.pending ? ' pending' : ''}`);
  node.append(el('div', 'who', ROLE_NAME[message.role] || message.role));
  node.append(el('div', 'text', message.text || (message.pending ? 'Listening…' : '')));
  if (message.action && message.action !== 'none') node.append(el('span', 'badge', `⚙ ${message.action}`));
  if (message.timings) {
    const t = message.timings;
    const parts = [];
    if (t.stt_ms != null) parts.push(`speech→text ${seconds(t.stt_ms)}`);
    if (t.llm_ms != null) parts.push(`assistant ${seconds(t.llm_ms)}`);
    if (t.first_audio_ms != null) parts.push(`first audio ${seconds(t.first_audio_ms)}`);
    if (t.total_ms != null) parts.push(`total ${seconds(t.total_ms)}`);
    node.append(el('span', 'timings', parts.join(' · ')));
  }
  return node;
}

function statusText() {
  if (recording) return 'Listening… click the microphone when you are done';
  if (connection !== 'open') return connection === 'reconnecting' ? 'Reconnecting…' : 'Connecting…';
  if (audioQueue.playing) return 'Speaking… (click the microphone to interrupt)';
  return STAGE_TEXT[state.stage] || 'Ready';
}

function render() {
  els.connection.textContent = { open: 'connected', connecting: 'connecting…', reconnecting: 'reconnecting…', closed: 'disconnected' }[connection] || connection;
  els.connection.className = `pill ${connection}`;
  els.status.textContent = statusText();
  els.mic.classList.toggle('recording', !!recording);
  els.mic.setAttribute('aria-label', recording ? 'Stop recording' : 'Start recording');
  els.mic.disabled = connection !== 'open';

  const box = els.conversation;
  const stickToBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  box.replaceChildren(...(state.messages.length ? state.messages.map(bubble) : [emptyHint()]));
  if (stickToBottom) box.scrollTop = box.scrollHeight;
}

let hint = null;
function emptyHint() {
  hint ??= (() => {
    const p = el('p', 'empty');
    p.append('Click the microphone and speak, or type below.', document.createElement('br'), 'Try: ',
             el('em', '', '“What is the weather in Mumbai?”'), ' · ', el('em', '', '“Send a message to my team that I will be late”'));
    return p;
  })();
  return hint;
}

function showBanner() {
  const problems = [];
  if (config.chat && !config.chat.configured) problems.push(`Chat is not configured: ${config.chat.detail || 'missing LLM key'}`);
  if (config.stt && !config.stt.configured) problems.push(`Voice input unavailable: ${config.stt.detail || 'speech service not configured'}`);
  if (config.tts && !config.tts.configured) problems.push(`Spoken replies unavailable: ${config.tts.detail || 'voice not configured'}`);
  if (!navigator.mediaDevices || !window.MediaRecorder) problems.push('This browser cannot record audio. Typing still works.');
  if (!(window.SpeechRecognition || window.webkitSpeechRecognition)) {
    els.captions.checked = false;
    els.captions.disabled = true;
  }
  els.banner.hidden = problems.length === 0;
  els.banner.textContent = problems.join(' · ');
}

// ------------------------------------------------------------------------ start
async function init() {
  render();
  try {
    config = await (await fetch('/ui-config')).json();
    showBanner();
  } catch {
    els.banner.hidden = false;
    els.banner.textContent = 'Cannot reach the server.';
  }
  if (config?.auth_required) {
    els.keyForm.hidden = false;
    els.connection.textContent = 'enter the API key';
  } else {
    connect();
  }
}

init();