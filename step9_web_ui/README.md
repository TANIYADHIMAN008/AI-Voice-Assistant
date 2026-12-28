# Step 9 – Web UI (full stack)

A web page with a **microphone button**, a **live transcript** and the assistant's **replies** (text and voice).
The browser talks to the backend through **one WebSocket**, which reaches n8n and comes back.

```mermaid
flowchart LR
    B["Browser page<br/>(mic button, transcript, replies)"] <-->|"WebSocket /ws<br/>JSON events"| S[FastAPI: web_ui]
    S -->|audio| STT[Speech-to-text<br/>step 6 providers]
    S -->|"transcript + history + secret"| N[n8n workflow<br/>step 8]
    N -->|"LLM, weather, Slack, log"| N
    N -->|"reply + action"| S
    S -->|sentence by sentence| TTS[Text-to-speech<br/>step 6 providers]
    TTS -->|audio chunks| S
```

## What you see

* **Mic button**: click to talk, click again (or just stop talking) to send. Space bar works too.
* **Live transcript**: while you speak the page shows live captions (Chrome/Edge); when the server finishes
  transcribing, they are replaced by the real transcript. A level ring around the button shows that the mic hears you.
* **Replies**: the text appears as soon as the assistant has it. The voice follows, one sentence at a time.
  A badge shows when n8n ran an action (`⚙ get_weather`, `⚙ send_message`), and small grey timings show where the time went.
* **Interrupt**: click the mic while the assistant is talking and it stops.
* Type instead of speaking, switch to Hindi, turn the voice off, start a new conversation: *Options*.

## Why it is fast

1. One persistent WebSocket: no new HTTP connection per step.
2. Staged events: the transcript, then the reply text, then audio arrive as each stage finishes instead of one big answer at the end.
3. **Sentence streaming**: the reply is split into sentences and the voice is generated one at a time, so the first sentence plays while
   the others are still being synthesised. `first_audio_ms` in the timings shows the gain.

## Folder layout

```
voice-agent/
├── step1_tts/ step2_stt/ step5_llm_agent/ step6_better_voice/ step7_api/ step8_n8n/
└── step9_web/
    ├── web_ui/
    │   ├── __init__.py          # import paths + correct MIME types on Windows
    │   ├── app.py               # step 8's app + /ws + /ui-config + the page at /app/
    │   ├── ws.py                # the WebSocket protocol (read the docstring at the top)
    │   └── static/              # the web page (served at /app/)
    │       ├── index.html
    │       ├── style.css
    │       ├── app.js           # wires the buttons and the screen to the modules below
    │       ├── ws-client.js     # WebSocket connection, reconnect, base64 helpers   (no DOM)
    │       ├── chat-state.js    # events -> what the screen shows                    (no DOM)
    │       ├── audio-queue.js   # plays the reply's audio chunks in order            (testable)
    │       ├── vad.js           # "stop recording when the person stops talking"     (no DOM)
    │       └── package.json     # {"type": "module"}, so Node can test the .js files
    ├── tests/                   # Python: conftest.py  test_ws.py  test_app.py
    ├── js_tests/                # Node:   chat-state / ws-client / vad / audio-queue
    ├── requirements.txt
    └── README.md
```

## Run it

Start n8n first (Step 8: `docker compose up -d`, workflow published), then:

```bash
cd step9_web
pip install -r ../step7_api/requirements.txt -r ../step8_n8n/requirements.txt -r requirements.txt
uvicorn web_ui.app:app --port 8000
```
Open **http://localhost:8000** (it redirects to `/app/`). The settings are the same `.env` as Steps 7–8
(`N8N_WEBHOOK_URL`, `N8N_WEBHOOK_SECRET`, `STT_PROVIDER`, `TTS_PROVIDER`, keys ...).
Without `N8N_WEBHOOK_URL` the assistant answers with the LLM directly (Step 7 behaviour).

* **ffmpeg must be installed** on the computer running the server: browsers record webm/mp4, and ffmpeg converts it
  (Windows: `winget install ffmpeg`, macOS: `brew install ffmpeg`, Linux: `sudo apt install ffmpeg`).
* The microphone only works on `http://localhost` or `https://`. Opening the page by your computer's network IP over plain http is blocked by the browser.
* If a service is not configured, a yellow banner at the top says which one (`/ui-config`); typing still works.
* `API_ACCESS_KEY` set on the server? The page asks for the key first.

## The WebSocket protocol

All frames are JSON text; audio is base64 inside JSON (about 33 % bigger than binary, but simple to read, log and test).

| Browser → server | Meaning |
|---|---|
| `{"type":"audio","data":"<base64>","mime":"audio/webm","language":"en","session_id":"…","speak":true}` | a recording |
| `{"type":"text","text":"…","session_id":"…","speak":true}` | a typed message |
| `{"type":"reset","session_id":"…"}` | forget the conversation |
| `{"type":"ping"}` | keep-alive |
| `{"type":"auth","api_key":"…"}` | first message, only if the server sets `API_ACCESS_KEY` |

| Server → browser | Meaning |
|---|---|
| `ready` | connected (chat engine, languages) |
| `status` (`transcribing` / `thinking` / `speaking`) | what the server is doing |
| `transcript` | what you said (`text`, `stt_ms`, `provider`) |
| `reply` | the answer text (`action`, `session_id`, `llm_ms`) |
| `audio` | one sentence of voice (`index`, `last`, `mime`, `data`) |
| `done` | turn finished, with `timings` (`stt_ms`, `llm_ms`, `first_audio_ms`, `total_ms`) |
| `error` | something failed (`code`, `message`, `request_id`); the connection stays open |

A failed voice never loses the answer: the text arrives first, then `error: tts_error`, then `done`.

## Security

* **Other websites cannot use your assistant.** The WebSocket refuses browser pages from another origin (HTTP 403).
  Only the page served by this server, or origins listed explicitly in `CORS_ORIGINS` (`*` does not count), may connect.
  Without this, any website you visit could talk to `localhost:8000` and trigger n8n actions such as Slack messages.
* The access key travels in the first WebSocket message (browsers cannot set headers on WebSockets, and a key in the URL ends up in logs).
* Replies are shown with `textContent`, never as HTML, so a reply containing markup cannot run code in the page.
* What you say is not written to the server log (only lengths and timings), as in Step 7.
* Live captions use the browser's own speech service (Chrome sends your voice to Google for them): turn them off in *Options*.

## Tests

```bash
pytest -q                          # 44 tests: protocol, errors, security, page serving (fake n8n / STT / TTS)
node --test js_tests/*.test.mjs    # 28 tests: reconnect logic, state, silence detection, audio queue (Node 18+)
```
Also checked, but not shipped: the real `index.html` + `app.js` driven in a simulated browser (jsdom) through typing, a voice turn with
auto-stop, errors, interruption, disconnect/reconnect and reset; and the whole live chain with a real WebSocket client,
uvicorn, n8n and ffmpeg (mock LLM / weather / Slack / speech-to-text).
**Not tested here:** a real browser, a real microphone, the browser's `MediaRecorder` formats, live captions, and autoplay rules.

## Troubleshooting

| Problem | Fix |
|---|---|
| "disconnected" / keeps reconnecting | server not running, or you opened the page from another origin |
| Microphone permission denied | click the lock icon in the address bar → allow the microphone → try again |
| `unsupported_audio` | ffmpeg is not installed on the server |
| `n8n_unreachable` / `n8n_auth_failed` | see Step 8's error table |
| `stt_not_configured` | add the key (`OPENAI_API_KEY` / `DEEPGRAM_API_KEY`) or set `STT_PROVIDER=google` |
| Text shows but no voice | check the banner / `tts_error`; set `TTS_PROVIDER=gtts` (needs internet) or `pyttsx3` (offline) |
| No sound although `audio` events arrive | the browser blocked autoplay: click anywhere on the page once and try again |
| Hindi shows `????` in the terminal | `chcp 65001` (only the console; the page is fine) |

## Ideas for Step 10
Wake word ("Hey Assistant"), true barge-in (cancel the server's work, not only the playback), streaming the LLM tokens,
or telephony. This step already has the pieces: one event stream, `cancel`-able turns would be the next addition.