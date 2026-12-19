# Step 6 – Better STT / TTS

Swap the free voice services of Steps 1–2 for higher-quality ones, then **measure** the
difference (accuracy, speed, cost) instead of guessing.

| Direction | Step 1–2 (baseline) | Step 6 (new) |
|-----------|---------------------|--------------|
| Speech-to-text | Google Web Speech (free, unofficial) | **OpenAI `gpt-transcribe`** (Whisper's successor), **Deepgram Nova-3** |
| Text-to-speech | pyttsx3 (offline), gTTS | **ElevenLabs** (`eleven_flash_v2_5`) |

## Folder layout

```
voice-agent/
├── step1_tts/  step2_stt/  step3_echo_bot/  step5_llm_agent/
└── step6_better_voice/
    ├── providers.py        # one interface per direction: 3 STT + 3 TTS services
    ├── benchmark.py        # record | stt | tts  -> tables with WER, speed, cost
    ├── better_agent.py     # the step 5 agent with selectable STT / TTS
    ├── .env.example
    ├── requirements.txt
    ├── README.md
    ├── samples/
    │   └── prompts.txt     # the 10 test sentences (5 English, 5 Hindi)
    └── tests/
        ├── test_providers.py
        ├── test_benchmark.py
        └── test_better_agent.py
```
Step 6 reuses steps 1, 2 and 5, so keep those folders next to it.

## Why these services (checked on 19 Dec 2026)

* **Whisper:** OpenAI's `whisper-1` is **deprecated and shuts down on 26 Feb 2027**. Its listed
  replacement is `gpt-transcribe` ($0.0045 / min), which also takes language hints for Hindi/English
  mixed speech. Set `OPENAI_STT_MODEL=whisper-1` if you want to test the old one until then.
* **OpenAI TTS is not used:** `tts-1`, `tts-1-hd` and `gpt-4o-mini-tts` are **deprecated and shut down
  on 6 Jan 2027**, and the replacement is the Realtime API, not `/v1/audio/speech`. A voice built on
  them would stop working in weeks, so ElevenLabs is the voice upgrade.
* **Deepgram Nova-3** supports Hindi (`language=hi`). If your account rejects it for Hindi, set
  `DEEPGRAM_MODEL=nova-2`.
* **ElevenLabs `eleven_flash_v2_5`** is the low-latency model and supports Hindi.
  `eleven_multilingual_v2` sounds richer but costs twice as much.

Sources: developers.openai.com/api/docs/deprecations · developers.openai.com/api/docs/models/gpt-transcribe ·
deepgram.com/pricing · elevenlabs.io/pricing/api. **Prices change: re-check before quoting them.**
They are stored in `providers.py` (`STT_PRICE_PER_MIN`, `TTS_PRICE_PER_1K_CHARS`).

## Setup

```bash
cd step6_better_voice
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env          # Windows: copy .env.example .env
```
Fill in only the keys you have (all optional except the LLM key for the agent). Services without a
key are skipped by the benchmark. **Never commit `.env`** (already in `.gitignore`).

## 1. Benchmark (this produces your comparison table)

```bash
# a) Record the 10 test sentences (read each aloud). Do it once per condition:
python benchmark.py record --tag quiet
python benchmark.py record --tag noisy        # fan / TV / music on, to test noise

# b) Accuracy + speed + cost of every speech-to-text service you have a key for
python benchmark.py stt
python benchmark.py stt --lang hi --tag noisy    # filter by language / condition

# c) Voices: speed + cost, and a BLIND listening test (names hidden) rating each clip 1-5
python benchmark.py tts --listen
```
Results go to `results/results_stt.md`, `results_stt.csv` (every file, what was said vs. what was
heard) and `results/results_tts.md`, plus the generated audio in `results/tts_out/`.

* **Accuracy = WER** (word error rate) = (wrong + missing + extra words) / words in the sentence.
  Lower is better; case, punctuation and the Hindi nukta dot are ignored.
* **Speed** = median seconds from sending the audio (or text) to getting the answer back.
* **Cost** = price table x 1,000 minutes (STT) or 1,000,000 characters (TTS).
* A service that errors is shown as `0/10 files OK` and is left out of the averages.

## 2. Run the agent with the new services

```bash
python better_agent.py                                   # best services you have keys for
python better_agent.py --stt google --tts gtts --log base.csv        # baseline (steps 1-2)
python better_agent.py --stt openai   --tts elevenlabs --log openai.csv
python better_agent.py --stt deepgram --tts elevenlabs --log deepgram.csv
python better_agent.py --lang hi --stt deepgram
python better_agent.py --text --mute                     # no mic / speaker needed
pytest -q                                                # 48 tests, no keys / internet needed
```
Each run prints the Step 5 latency line (`wait + STT + LLM + TTS = total`) and a summary on exit.
Hold the same 5-turn conversation with each combination and compare the **median total**.

## Comparison table (fill in with YOUR numbers from the benchmark)

Speech-to-text (10 sentences, quiet room):

| Service | Accuracy: WER English | WER Hindi | Speed (median) | Cost per 1,000 min | Notes |
|---|---|---|---|---|---|
| Google Web Speech (step 2) |  |  |  | free | unofficial endpoint, no key, no SLA |
| OpenAI gpt-transcribe |  |  |  | $4.50 | needs OPENAI_API_KEY |
| Deepgram Nova-3 |  |  |  | $4.30 | pre-recorded price; free signup credit |

Text-to-speech:

| Voice | Quality (blind rating /5) | Speed (median) | Cost per 1M characters | Notes |
|---|---|---|---|---|
| pyttsx3 (step 1) |  |  | free | offline, robotic, needs an OS Hindi voice |
| gTTS (step 1) |  |  | free | unofficial endpoint, needs internet |
| ElevenLabs Flash v2.5 |  |  | $40.00 | free plan has no commercial licence |

Example cost of a 100-turn conversation (about 8 s of speech and 200 characters of reply per turn):
gpt-transcribe ≈ $0.06 + ElevenLabs Flash ≈ $0.80. The LLM is billed separately.

## Error handling

| Situation | Behaviour |
|-----------|-----------|
| Missing key for a chosen service | clear message at start-up, before the microphone opens |
| Key rejected (HTTP 401/403), quota (429), server error, no internet | a `STTError` / `TTSError` with a plain message; the agent keeps listening and stops after 5 in a row |
| Service returns an empty transcript | treated as "nothing recognised" (counts as 100 % errors in the benchmark) |
| One service fails during a benchmark | that row shows `n/a`; the other services still run |