# Step 3 – Echo Bot

You speak, the bot says it back. Loops until you say **"exit"**.
Combines `step1_tts/tts.py` (text → speech) and `step2_stt/stt.py` (speech → text).

## Setup

```
voice-agent/
├── step1_tts/
├── step2_stt/
└── step3_echo_bot/     <- you are here
```

Keep the three folders side by side (this step imports the other two), then:

```bash
cd step3_echo_bot
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```
PyAudio and offline-voice install notes are in the step 1 and step 2 READMEs.
Internet is required (Google speech recognition; gTTS if used).

## Run

```bash
python echo_bot.py                       # English
python echo_bot.py --lang hi             # Hindi
python echo_bot.py --prefix "You said"   # "You said <your sentence>"
python echo_bot.py --engine gtts         # nicer voice, needs internet
python echo_bot.py --device 1            # choose microphone
```
Stop by saying **exit** / **quit** (Hindi: **एग्जिट**, **बंद करो**) or pressing Ctrl+C.
Only *short* utterances (≤ 3 words) count as exit commands, so
"I want to exit the building" is simply echoed.

Tests (no mic/speaker needed): `pytest -q`

## Code structure

| Piece | Role |
|-------|------|
| `is_exit_command(text)` | Pure function: short sentence + exit word → True. Handles Hindi spelling variants (nukta removed). |
| `EchoBot` | The loop. Receives `listen()` and `speak()` functions, so it has no hardware code and is unit-tested with fakes. |
| `make_listener()` | Opens the mic **only while listening**, then transcribes with `stt.transcribe`. |
| `make_speaker()` | Wraps `tts.speak` with per-sentence language detection. |
| `main()` | Argument parsing, mic calibration (once), top-level error handling. |

### The loop
```
greet
repeat:
    text = listen()            # mic -> Google STT
    if exit word  -> say goodbye, stop
    speak(text)                # TTS (blocking: next listen starts after it ends)
```

### Error handling
| Situation | Behaviour |
|-----------|-----------|
| Nobody speaks (`WaitTimeoutError`) | prints "(silence)", listens again |
| Speech not understood (`UnknownValueError`) | bot says "Sorry, I did not catch that." |
| No internet / mic problem (`STTError`) | counted; after `--max-errors` (5) **consecutive** failures the bot exits with code 1. A good turn resets the counter. |
| TTS fails (`TTSError`) | printed, loop continues (the text is still shown) |
| Ctrl+C | clean exit |
| No microphone / PyAudio | clear message, exit code 1 |

### Why the bot does not hear itself
`speak()` is blocking and the mic is closed during playback. Opening it fresh
for each turn also discards audio buffered while the bot was talking, which
prevents the echo feedback loop (use headphones if your speakers are loud).