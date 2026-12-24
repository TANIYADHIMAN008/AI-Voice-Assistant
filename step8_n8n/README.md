# Step 8 – n8n workflow integration

The FastAPI service no longer talks to the LLM itself. It sends the transcript to an **n8n webhook**;
the n8n workflow asks the LLM, performs **actions**, logs the conversation and returns the reply text.

```mermaid
flowchart LR
    V[Voice client / browser] -->|audio| T[POST /transcribe]
    V -->|text| C[POST /chat]
    C -->|"JSON: session_id, message, history + X-Webhook-Secret"| W[n8n Webhook]
    W --> P[Prepare request] --> L1[LLM: decide]
    L1 --> D[Parse decision] --> S{Which action?}
    S -->|get_weather| G[Geocode city] --> F[Get weather] --> L2[LLM: phrase the answer] --> R
    S -->|send_message| N[Send to Slack / Discord] --> R
    S -->|none| X[Direct reply] --> R
    R[Respond to Webhook] -->|"JSON: reply, action"| C
    R --> LOG[Append conversations.jsonl]
    C -->|reply text| V
    V -->|text| SP[POST /speak] -->|audio| V
```

## Webhook flow, step by step

1. **API → n8n.** `/chat` POSTs `{session_id, message, history}` to `N8N_WEBHOOK_URL` with the header
   `X-Webhook-Secret`. The API keeps the conversation memory (Step 7) and sends the last messages as `history`,
   so the workflow itself stays stateless.
2. **Webhook node** checks the secret (credential *Voice API webhook secret*): wrong/missing → HTTP 403.
3. **Prepare decision request** (Code) builds the first LLM request. The system prompt tells the model to answer
   with one JSON object: `{"action": "none | get_weather | send_message", "reply", "city", "message"}`.
4. **LLM: decide** (HTTP Request → Anthropic Messages API, key stored in the *Anthropic API key* credential).
5. **Parse decision** (Code) reads the JSON. Broken JSON is never read aloud: it becomes a polite fallback sentence.
   Broadcast mentions (`@channel`, `<!here>`) are stripped from messages to be sent.
6. **Which action?** (Switch) routes the request:
   * `get_weather` → *Geocode city* → *Get weather* (Open-Meteo, no key) → *Weather facts* → **LLM: phrase the answer**
     (second LLM call, so the spoken answer is natural and uses only the real data).
   * `send_message` → *Send notification* (POST to a Slack/Discord webhook URL) → *Notification result*:
     if Slack fails the assistant says so instead of pretending.
   * `none` → *Direct reply*.
7. **Respond to Webhook** returns `{"reply", "action", "session_id"}` to the API. This happens **before** logging, so logging never slows the answer.
8. **Prepare log line → Append to conversations.jsonl** writes one JSON line per turn.
9. **API → client.** `/chat` stores the exchange in the session memory and returns the reply plus `action`.

## Actions

| Action | Trigger by voice | What n8n does |
|---|---|---|
| **Look up data from an API** | "What is the weather in Mumbai?" / "मुंबई का मौसम कैसा है" | geocoding + forecast (Open-Meteo), then the LLM phrases the answer |
| **Send a message** | "Send a message to my team that I will be late" | POSTs the note to Slack (or Discord) and confirms; if it fails, says so |
| **Save every conversation** | every turn, automatically | appends a JSON line to `n8n-files/conversations.jsonl` |

## Folder layout

```
voice-agent/
├── step1_tts/ step2_stt/ step5_llm_agent/ step6_better_voice/ step7_api/
└── step8_n8n/
    ├── make_workflow.py              # builds workflow/voice-assistant.workflow.json (readable JavaScript inside)
    ├── workflow/
    │   └── voice-assistant.workflow.json     # import this in n8n
    ├── docker-compose.yml            # n8n in Docker
    ├── n8n-files/                    # conversations.jsonl appears here
    ├── n8n_api/
    │   ├── __init__.py
    │   ├── n8n_client.py             # POSTs to the webhook, turns every failure into a clear error
    │   └── app.py                    # step 7's API with /chat answered by n8n (+ GET /n8n/status)
    ├── voice_client.py               # mic -> /transcribe -> /chat -> /speak -> speaker  (the voice demo)
    ├── tests/  conftest.py  test_n8n_client.py  test_app.py  test_voice_client.py
    ├── .env.example   requirements.txt   README.md
```

## Setup

### 1. Start n8n
```bash
cd step8_n8n
python make_workflow.py                 # (re)creates workflow/voice-assistant.workflow.json
docker compose up -d
```
Open **http://localhost:5678** and create the owner account (first start only).
Linux: if logging fails with "permission denied", run `sudo chown 1000:1000 n8n-files`.

### 2. Import the workflow
UI: *Workflows → ⋯ → Import from file* → `workflow/voice-assistant.workflow.json`.
Or CLI: `docker compose exec n8n n8n import:workflow --input=/workflows/voice-assistant.workflow.json`

### 3. Create the 2 credentials (Credentials → Create → **Header Auth**)

| Credential name | Header name | Value |
|---|---|---|
| `Anthropic API key` | `x-api-key` | your Anthropic API key |
| `Voice API webhook secret` | `X-Webhook-Secret` | a long random string (`python -c "import secrets; print(secrets.token_urlsafe(32))"`) |

Open the three nodes with a red warning (**Webhook**, **LLM: decide**, **LLM: phrase the answer**) and select the credential.
The LLM key therefore lives only in n8n, never in the repository or the API.

### 4. Slack or Discord
* **Slack:** create an *Incoming Webhook* (api.slack.com/messaging/webhooks) and copy its URL.
* **Discord:** channel settings → Integrations → Webhooks → copy the URL and **add `/slack` at the end**.

Paste the URL into the **Send notification** node (field *URL*). Without it the assistant answers
"Sorry, I could not send that message."

### 5. Publish
Click **Publish** (older versions: the *Active* toggle). Production URL: `http://localhost:5678/webhook/voice-assistant`.
While building you can use *Listen for test event* and the `/webhook-test/` URL, but it only works once per click.

### 6. Point the API at n8n
Add to `step7_api/.env` (see `.env.example`):
```
N8N_WEBHOOK_URL=http://localhost:5678/webhook/voice-assistant
N8N_WEBHOOK_SECRET=<the same secret as in the n8n credential>
```
```bash
cd step8_n8n
pip install -r ../step7_api/requirements.txt -r requirements.txt
uvicorn n8n_api.app:app --reload --port 8000      # Swagger: http://localhost:8000/docs
curl http://localhost:8000/n8n/status             # {"configured": true, "reachable": true, ...}
```
The API runs on your computer and n8n in Docker, so `localhost` works. If the API ever runs in a container too,
use `http://n8n:5678/...` or `http://host.docker.internal:5678/...`.

## Demo

```bash
# text
curl -X POST localhost:8000/chat -H "Content-Type: application/json" -d '{"message": "What is the weather in Mumbai?"}'
curl -X POST localhost:8000/chat -H "Content-Type: application/json" -d '{"message": "Send a message to my team that I will be late"}'
# voice (microphone -> transcribe -> n8n -> speaker)
python voice_client.py            # say: "Send a message to my team that I will be late"
python voice_client.py --lang hi
python voice_client.py --text     # no microphone
```
Expected: the note shows up in Slack/Discord, the assistant says "Done, I sent that to your team", `n8n-files/conversations.jsonl`
gets a new line, and n8n → *Executions* shows the run with every node's input and output (good for the screenshot).
Windows PowerShell: use `Invoke-RestMethod -Method Post -Uri http://localhost:8000/chat -ContentType "application/json" -Body '{"message": "..."}'`.

## Add your own action (e.g. create a calendar event)
1. In **Prepare decision request** add the new action name and a rule to the system prompt.
2. In **Parse decision** add the name to `ACTIONS`.
3. In **Which action?** add a rule (output) and connect it to your nodes (Google Calendar, Gmail, ...).
4. End the branch with a Code node returning `{session_id, user_message, action, reply, detail}` and connect it to **Respond to Webhook**.

Prefer Google Sheets over a file? Replace the last two nodes (*Prepare log line*, *Append to conversations.jsonl*) with *Google Sheets → Append row*.

## Errors you may see

| API error code | Meaning / fix |
|---|---|
| `n8n_unreachable` | n8n is not running: `docker compose up -d` |
| `n8n_auth_failed` | `N8N_WEBHOOK_SECRET` differs from the *Voice API webhook secret* credential |
| `n8n_webhook_not_found` | workflow not published, or you used the `/webhook-test/` URL |
| `n8n_workflow_error` | a node failed: n8n → *Executions* shows which one (often the LLM credential) |
| `n8n_bad_reply` | the workflow did not return `{"reply": "..."}` |
| `n8n_timeout` | no answer within `N8N_TIMEOUT_SECONDS` |

## Privacy and security
* The webhook is protected by a secret header. Do not expose n8n (port 5678) to the internet without HTTPS and a firewall.
* `conversations.jsonl` and n8n's execution history contain what users said. Keep them private (`n8n-files/` is git-ignored); n8n deletes old executions automatically.
* *send_message* posts exactly what the model wrote from your speech; only use a channel you control.

## Tests
```bash
pytest -q       # 44 tests: fake n8n, no Docker / keys / internet needed
```
Separately I ran the generated workflow in a real n8n 2.50.18 with a mock LLM, weather service and Slack hook
(auth, routing, both actions, memory/history, failure paths, logging) and the whole chain FastAPI → n8n → back.
**Not tested:** the real Anthropic, Open-Meteo, Slack/Discord calls, Docker, and the n8n editor screens.

## Latency
Weather questions make two LLM calls and two API calls, so they take longer than plain answers.
n8n adds roughly 0.1–0.3 s per request. Measure yours: `/chat` returns `llm_ms` (the whole workflow time).