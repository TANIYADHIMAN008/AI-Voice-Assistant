# Step 5 – LLM-Powered Voice Agent

Replaces the fixed rules of Step 4 with a language model (Claude by default, OpenAI optional).

    Mic -> STT -> LLM -> TTS -> Speaker

## Folder layout

```
voice-agent/
├── step1_tts/
├── step2_stt/
├── step3_echo_bot/
└── step5_llm_agent/
    ├── llm_agent.py        # voice loop, latency measurement, CLI
    ├── llm.py              # settings (.env), system prompt, memory, Claude/OpenAI clients
    ├── .env.example        # copy to .env and add your key
    ├── requirements.txt
    ├── README.md
    └── tests/
        ├── test_llm.py
        └── test_llm_agent.py
```
(Step 4 may sit next to these folders too; Step 5 does not need it.)

## Setup

```bash
cd step5_llm_agent
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env          # Windows: copy .env.example .env
```
Open `.env` and put in your key. **Never put the key in the code and never commit `.env`**
(it is already listed in the repository's `.gitignore`).

```
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=your-key-here
```
For OpenAI: `LLM_PROVIDER=openai` and `OPENAI_API_KEY=...`. Optional `LLM_MODEL=` picks another model.
The default models are `claude-haiku-5-5` and `gpt-4o-mini`; if your account does not have the
default, the agent tells you ("Model ... was not found") and you set `LLM_MODEL`.

## Run

```bash
python llm_agent.py                    # speak English
python llm_agent.py --lang hi          # speak Hindi
python llm_agent.py --provider openai
python llm_agent.py --history 20       # remember the last 20 messages
python llm_agent.py --log chat.csv     # save every turn and its timings
python llm_agent.py --text             # type instead of speaking (no microphone)
python llm_agent.py --text --mute      # type, and print only
pytest -q                              # 38 tests, no mic / internet / API key needed
```
Say **exit** (or press Ctrl+C) to stop. A sentence that merely *starts* with "exit" also stops it;
a long sentence that only contains the word does not.

## System prompt (persona + spoken style)

It lives in `llm.py` (`DEFAULT_SYSTEM_PROMPT`). `{name}` and `{now}` are filled in on every
request, so the model always knows its name and the current date and time. Use `--prompt-file`
to try your own.

```text
You are {name}, a friendly voice assistant. You are talking with the user out loud: their words reach you through speech recognition, and your reply is read aloud by a text-to-speech voice.

How to answer:
- Keep it short: one to three sentences, about 40 words at most, unless the user asks for more detail.
- Speak naturally, like a helpful friend. Start with the answer. No filler such as "Certainly!" or "Great question!".
- Plain spoken text only: no markdown, bullet points, numbered lists, headings, emojis, code blocks or links. Write symbols and numbers the way you would say them.
- Reply in the language the user spoke: English or Hindi (use Devanagari script for Hindi). If they mix languages, follow their last sentence.
- Speech recognition can make mistakes. If something is unclear or does not make sense, ask one short clarifying question instead of guessing.
- You cannot look up live information such as weather, news or prices. Say so briefly and offer what you can do instead.
- Be honest. If you do not know something, say so.

Current date and time: {now}.
```

## Conversation memory

`Conversation` keeps the **last N messages** (default 10 = 5 question/answer pairs, `--history N`).
Every request sends that history plus the new question. A question is stored only together with
its answer, so a failed request never leaves a half-finished exchange. The history always starts
with a user message, as the APIs require.

## Latency measurement

For every turn the agent prints how long it took from **the end of your speech to the moment the
reply starts playing**, split into four parts:

```
[latency] wait 0.80s + STT 1.10s + LLM 0.90s + TTS 0.70s = 3.50s  (end of speech -> reply starts)
```

| Part | What it measures |
|------|------------------|
| wait | the silence the recogniser needs to decide you finished (`--pause`, default 0.8 s) |
| STT  | recording returned -> transcript ready (network round-trip to Google) |
| LLM  | transcript ready -> full reply received |
| TTS  | reply received -> sound starts (gTTS: generating the MP3; pyttsx3: starting the voice) |

When you exit, a summary (mean / median / min / max) is printed. `--log chat.csv` also saves each
turn with its four timings. To report a number: hold a 5+ turn conversation and quote the summary.
Ways to lower it: smaller model, shorter replies (`--max-tokens`), lower `--pause`, offline pyttsx3
voice, and (Step 10) streaming the reply sentence by sentence.

## Error handling

| Situation | Behaviour |
|-----------|-----------|
| API key missing | clear message at start-up, before the microphone opens |
| Key rejected / unknown model | stops with a clear message (retrying cannot help) |
| No internet, rate limit, API error | the agent says it is having trouble, keeps listening; stops after 5 in a row |
| Reply cut off at the token limit | trimmed back to the last full sentence |
| Silence / unclear speech / STT outage | same handling as steps 2-4 |
| TTS failure | the text is still printed; the loop continues |