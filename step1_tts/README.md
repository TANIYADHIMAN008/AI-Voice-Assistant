# Step 1 – Text-to-Speech (English + Hindi)

A small CLI that turns text into speech using either an **offline** engine
(`pyttsx3`) or an **online** one (`gTTS`).

## Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Offline voices come from your OS:

| OS      | Engine used by pyttsx3 | Hindi voice |
|---------|------------------------|-------------|
| Windows | SAPI5                  | Settings → Time & Language → Speech → add **Hindi** (Kalpana/Hemant) |
| macOS   | NSSpeechSynthesizer    | System Settings → Accessibility → Spoken Content → add **Lekha** |
| Linux   | eSpeak                 | `sudo apt install espeak-ng` (includes Hindi) |

## Run

```bash
python tts.py "Hello, how are you?"                 # English (auto-detected)
python tts.py "नमस्ते, आप कैसे हैं?"                   # Hindi (auto-detected)
python tts.py --engine gtts "Better sounding voice" # online, Google voice
python tts.py --engine gtts --lang hi "धन्यवाद"
python tts.py --save out.wav --engine pyttsx3 "Save to a file"
python tts.py --demo                                # English + Hindi sample
python tts.py --list-voices                         # what pyttsx3 can see
python tts.py                                       # interactive prompt
```

`--engine auto` (default) uses pyttsx3 when a voice for that language exists,
otherwise falls back to gTTS.

Tests (no speaker/internet needed): `pytest -q`

## How the audio is generated

* **pyttsx3**: text → OS speech driver (SAPI5 / NSSpeech / eSpeak) → the
  driver converts text to phonemes and synthesizes a waveform → played on the
  speaker (or written to a WAV/AIFF file with `--save`). Fully offline.
* **gTTS**: text → HTTPS request to Google's TTS service → Google returns an
  **MP3** → we decode and play it with `pygame.mixer` (or save it).
* **Language**: if the text contains Devanagari characters (U+0900–U+097F) we
  choose Hindi, else English. Override with `--lang`.

## Code layout

* `TTSEngine` – abstract interface (`speak`, `save`)
* `Pyttsx3Engine`, `GTTSEngine` – the two implementations
* `get_engine()` – factory incl. offline→online fallback
* `speak()` – reusable function that later steps import
* `main()` / `interactive()` – CLI; every expected failure is a `TTSError`
