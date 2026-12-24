
"""Builds workflow/voice-assistant.workflow.json, the n8n workflow of Step 8.

    python make_workflow.py

Import the result in n8n (Workflows -> Import from file).
"""

import json
import sys
from pathlib import Path

WEBHOOK_PATH = "voice-assistant"
LOG_FILE = "/home/node/.n8n-files/conversations.jsonl"
SLACK_PLACEHOLDER = "PASTE-YOUR-SLACK-OR-DISCORD-WEBHOOK-URL-HERE"

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


# ---------------------------------------------------------------------------
# JavaScript of the Code nodes
# ---------------------------------------------------------------------------

PREPARE_JS = r'''// Prepare the first Gemini request.
const ASSISTANT_NAME = 'Mitra';
const MODEL = 'gemini-3.5-flash-lite';
const MAX_TOKENS = 300;
const DEFAULT_CITY = 'Delhi';
const MAX_HISTORY = 10;

const body = $input.first().json.body || {};
const message = String(body.message || '').trim();

if (!message) {
  throw new Error('The request body needs a "message" field.');
}

const history = (Array.isArray(body.history) ? body.history : [])
  .filter(m =>
    m &&
    ['user', 'assistant'].includes(m.role) &&
    typeof m.content === 'string' &&
    m.content.trim()
  )
  .slice(-MAX_HISTORY)
  .map(m => ({ role: m.role, content: m.content }));

while (history.length && history[0].role !== 'user') {
  history.shift();
}

const now = $now.toFormat('cccc, d LLLL yyyy, h:mm a');

const system = `You are ${ASSISTANT_NAME}, a friendly voice assistant. Your reply is read aloud by a text-to-speech voice.
Decide what to do with the user's latest message and answer with ONE JSON object and nothing else:
{"action": "none" | "get_weather" | "send_message", "reply": "...", "city": "...", "message": "..."}

Actions:
- "get_weather": the user asks about the current weather or temperature somewhere. Put the city (English name) in "city"; if they named none use "${DEFAULT_CITY}". Set "reply" to "".
- "send_message": the user clearly asks you to send, post or notify someone. Put the note to send in "message". Set "reply" to a short spoken confirmation.
- "none": anything else. Put your spoken answer in "reply".

Rules for "reply": one to three short sentences, plain text only, in the language the user spoke (English or Hindi in Devanagari script). Never claim to have done something unless the action is "send_message".
Current date and time: ${now}.`;

const contents = [...history, { role: 'user', content: message }].map(m => ({
  role: m.role === 'assistant' ? 'model' : 'user',
  parts: [{ text: m.content }]
}));

return [{
  json: {
    session_id: String(body.session_id || ''),
    message,
    history,
    now,
    assistant_name: ASSISTANT_NAME,
    default_city: DEFAULT_CITY,
    model: MODEL,
    max_tokens: MAX_TOKENS,
    llmBody: {
      systemInstruction: {
        parts: [{ text: system }]
      },
      contents,
      generationConfig: {
        maxOutputTokens: MAX_TOKENS,
        responseMimeType: 'application/json'
      }
    }
  }
}];'''


PARSE_JS = r'''// Parse Gemini's JSON decision.
const ctx = $('Prepare decision request').first().json;

const text = $input.first().json.candidates?.[0]?.content?.parts
  ?.map(p => p.text || '').join('').trim() || '';

let data = null;
const start = text.indexOf('{');
const end = text.lastIndexOf('}');

if (start !== -1 && end > start) {
  try {
    data = JSON.parse(text.slice(start, end + 1));
  } catch (e) {
    data = null;
  }
}

const ACTIONS = ['none', 'get_weather', 'send_message'];

let action = data && ACTIONS.includes(data.action)
  ? data.action
  : 'none';

let reply = data
  ? (typeof data.reply === 'string' ? data.reply.trim() : '')
  : (text.startsWith('{') ? '' : text);

const city = String((data && data.city) || '')
  .replace(/[^\p{L}\s.'-]/gu, '')
  .trim()
  .slice(0, 60) || ctx.default_city;

const note = String((data && data.message) || '')
  .replace(/<!(channel|here|everyone)[^>]*>|@(channel|here|everyone)\b/gi, '')
  .replace(/\s+/g, ' ')
  .trim()
  .slice(0, 500);

if (action === 'send_message' && !note) {
  action = 'none';
  reply = 'What would you like me to send?';
}

if (action === 'none' && !reply) {
  reply = 'Sorry, I could not think of an answer.';
}

return [{
  json: { ...ctx, action, reply, city, note }
}];'''


WEATHER_FACTS_JS = r'''// Prepare weather facts and the second Gemini request.
const ctx = $('Parse decision').first().json;
const geo = $('Geocode city').first().json;
const fc = $input.first().json;

const place = geo.results && geo.results[0];

const CODES = {
  0: 'clear sky',
  1: 'mostly clear',
  2: 'partly cloudy',
  3: 'overcast',
  45: 'fog',
  48: 'fog',
  51: 'light drizzle',
  53: 'drizzle',
  55: 'heavy drizzle',
  61: 'light rain',
  63: 'rain',
  65: 'heavy rain',
  71: 'light snow',
  73: 'snow',
  75: 'heavy snow',
  80: 'rain showers',
  81: 'rain showers',
  82: 'violent rain showers',
  95: 'a thunderstorm',
  96: 'a thunderstorm with hail',
  99: 'a thunderstorm with hail'
};

let facts;

if (!place) {
  facts = `Lookup failed: no place called "${ctx.city}" was found.`;
} else if (fc.error || !fc.current) {
  facts = 'Lookup failed: the weather service did not answer.';
} else {
  const c = fc.current;

  facts = `Current weather in ${place.name}${place.country ? ', ' + place.country : ''}: ${Math.round(c.temperature_2m)} degrees Celsius, `
    + `${CODES[c.weather_code] || 'unsettled weather'}, wind ${Math.round(c.wind_speed_10m)} kilometres per hour.`;
}

const system = `You are ${ctx.assistant_name}, a friendly voice assistant. Your reply is read aloud by a text-to-speech voice.
Answer the user's latest message using the TOOL RESULT below, in one to three short spoken sentences. Plain text only, in the language the user spoke (English or Hindi in Devanagari script).
If the tool result says the lookup failed, say briefly that you could not get it right now. Never invent data.
TOOL RESULT: ${facts}`;

const contents = [...ctx.history, {
  role: 'user',
  content: ctx.message
}].map(m => ({
  role: m.role === 'assistant' ? 'model' : 'user',
  parts: [{ text: m.content || '' }]
}));

return [{
  json: {
    ...ctx,
    detail: facts,
    llmBody: {
      systemInstruction: {
        parts: [{ text: system }]
      },
      contents,
      generationConfig: {
        maxOutputTokens: ctx.max_tokens
      }
    }
  }
}];'''


WEATHER_REPLY_JS = r'''const ctx = $('Weather facts').first().json;

const text = $input.first().json.candidates?.[0]?.content?.parts
  ?.map(p => p.text || '').join('').trim() || '';

return [{
  json: {
    session_id: ctx.session_id,
    user_message: ctx.message,
    action: 'get_weather',
    reply: text || ctx.detail,
    detail: ctx.detail
  }
}];'''


NOTIFY_RESULT_JS = r'''const ctx = $('Parse decision').first().json;
const failed = !!$input.first().json.error;

return [{
  json: {
    session_id: ctx.session_id,
    user_message: ctx.message,
    action: 'send_message',
    reply: failed
      ? 'Sorry, I could not send that message.'
      : (ctx.reply || 'Done, I sent that message.'),
    detail: failed ? 'send failed' : 'sent: ' + ctx.note
  }
}];'''


DIRECT_REPLY_JS = r'''const ctx = $input.first().json;

return [{
  json: {
    session_id: ctx.session_id,
    user_message: ctx.message,
    action: 'none',
    reply: ctx.reply,
    detail: ''
  }
}];'''


LOG_LINE_JS = r'''// Prepare one JSON line for the conversation log.
const d = $input.first().json;

const line = JSON.stringify({
  time: new Date().toISOString(),
  session_id: d.session_id,
  user: d.user_message,
  reply: d.reply,
  action: d.action,
  detail: d.detail || null
}) + '\n';

const data = await this.helpers.prepareBinaryData(
  Buffer.from(line, 'utf8'),
  'conversations.jsonl',
  'application/x-ndjson'
);

return [{
  json: d,
  binary: { data }
}];'''


# ---------------------------------------------------------------------------
# n8n JSON helpers
# ---------------------------------------------------------------------------

GEMINI_CRED = {
    "httpHeaderAuth": {
        "id": "gemini-key",
        "name": "Gemini API key"
    }
}

WEBHOOK_CRED = {
    "httpHeaderAuth": {
        "id": "webhook-secret",
        "name": "Voice API webhook secret"
    }
}


def node(id_, name, type_, version, pos, parameters, **extra):
    item = {
        "id": id_,
        "name": name,
        "type": type_,
        "typeVersion": version,
        "position": list(pos),
        "parameters": parameters
    }
    item.update(extra)
    return item


def code(id_, name, pos, js):
    return node(
        id_,
        name,
        "n8n-nodes-base.code",
        2,
        pos,
        {"jsCode": js}
    )


def llm_call(id_, name, pos):
    """HTTP request to Gemini. The API key stays in an n8n Header Auth credential."""

    return node(
        id_,
        name,
        "n8n-nodes-base.httpRequest",
        4.2,
        pos,
        {
            "method": "POST",
            "url": f"={{{{ '{GEMINI_URL}/' + $json.model + ':generateContent' }}}}",
            "authentication": "genericCredentialType",
            "genericAuthType": "httpHeaderAuth",
            "sendHeaders": True,
            "headerParameters": {
                "parameters": [
                    {
                        "name": "content-type",
                        "value": "application/json"
                    }
                ]
            },
            "sendBody": True,
            "specifyBody": "json",
            "jsonBody": "={{ $json.llmBody }}",
            "options": {"timeout": 30000}
        },
        credentials=GEMINI_CRED,
        retryOnFail=True,
        maxTries=2,
        waitBetweenTries=1000
    )


def route(value):
    return {
        "conditions": {
            "options": {
                "caseSensitive": True,
                "leftValue": "",
                "typeValidation": "strict",
                "version": 2
            },
            "conditions": [
                {
                    "id": f"rule-{value}",
                    "leftValue": "={{ $json.action }}",
                    "rightValue": value,
                    "operator": {
                        "type": "string",
                        "operation": "equals"
                    }
                }
            ],
            "combinator": "and"
        },
        "renameOutput": True,
        "outputKey": value
    }


def sticky(id_, text, pos, width, height, color):
    return node(
        id_,
        f"Note {id_}",
        "n8n-nodes-base.stickyNote",
        1,
        pos,
        {
            "content": text,
            "width": width,
            "height": height,
            "color": color
        }
    )


def build():
    nodes = [
        sticky(
            "note-setup",
            "## Setup (3 clicks)\n"
            "1. Create credential **Header Auth** named *Gemini API key*: "
            "Name `x-goog-api-key`, Value = your Gemini API key.\n"
            "2. Create **Header Auth** named *Voice API webhook secret*: "
            "Name `X-Webhook-Secret`, Value = the same secret as "
            "N8N_WEBHOOK_SECRET in the API's .env.\n"
            "3. In *Send notification* paste your Slack (or Discord + `/slack`) "
            "webhook URL.\n\nThen **Publish** the workflow.",
            (-40, -260),
            560,
            250,
            5
        ),

        sticky(
            "note-flow",
            "## Flow\n"
            "Webhook receives the transcript -> Gemini decides (JSON) -> branch:\n"
            "- **get_weather**: look up the city, then Gemini phrases the answer\n"
            "- **send_message**: post to Slack/Discord\n"
            "- **none**: answer directly\n"
            "-> reply goes back to the FastAPI service -> "
            "the turn is appended to `conversations.jsonl`.",
            (580, -260),
            700,
            250,
            4
        ),

        node(
            "webhook",
            "Webhook",
            "n8n-nodes-base.webhook",
            2,
            (0, 300),
            {
                "httpMethod": "POST",
                "path": WEBHOOK_PATH,
                "authentication": "headerAuth",
                "responseMode": "responseNode",
                "options": {}
            },
            credentials=WEBHOOK_CRED,
            webhookId="6f1d2b6c-7a1e-4c55-9f3a-voiceassist01"
        ),

        code("prepare", "Prepare decision request", (240, 300), PREPARE_JS),
        llm_call("llm-decide", "LLM: decide", (480, 300)),
        code("parse", "Parse decision", (720, 300), PARSE_JS),

        node(
            "switch",
            "Which action?",
            "n8n-nodes-base.switch",
            3.2,
            (960, 300),
            {
                "rules": {
                    "values": [
                        route("get_weather"),
                        route("send_message")
                    ]
                },
                "options": {
                    "fallbackOutput": "extra",
                    "renameFallbackOutput": "none"
                }
            }
        ),

        node(
            "geocode",
            "Geocode city",
            "n8n-nodes-base.httpRequest",
            4.2,
            (1220, 80),
            {
                "method": "GET",
                "url": GEOCODE_URL,
                "sendQuery": True,
                "queryParameters": {
                    "parameters": [
                        {"name": "name", "value": "={{ $json.city }}"},
                        {"name": "count", "value": "1"}
                    ]
                },
                "options": {"timeout": 10000}
            },
            onError="continueRegularOutput"
        ),

        node(
            "forecast",
            "Get weather",
            "n8n-nodes-base.httpRequest",
            4.2,
            (1460, 80),
            {
                "method": "GET",
                "url": FORECAST_URL,
                "sendQuery": True,
                "queryParameters": {
                    "parameters": [
                        {
                            "name": "latitude",
                            "value": "={{ $json.results?.[0]?.latitude ?? '' }}"
                        },
                        {
                            "name": "longitude",
                            "value": "={{ $json.results?.[0]?.longitude ?? '' }}"
                        },
                        {
                            "name": "current",
                            "value": "temperature_2m,weather_code,wind_speed_10m"
                        }
                    ]
                },
                "options": {"timeout": 10000}
            },
            onError="continueRegularOutput"
        ),

        code("weather-facts", "Weather facts", (1700, 80), WEATHER_FACTS_JS),
        llm_call("llm-compose", "LLM: phrase the answer", (1940, 80)),
        code("weather-reply", "Weather reply", (2180, 80), WEATHER_REPLY_JS),

        node(
            "notify",
            "Send notification",
            "n8n-nodes-base.httpRequest",
            4.2,
            (1220, 300),
            {
                "method": "POST",
                "url": SLACK_PLACEHOLDER,
                "sendBody": True,
                "specifyBody": "json",
                "jsonBody": "={{ { text: 'Voice assistant: ' + $json.note } }}",
                "options": {"timeout": 10000}
            },
            onError="continueRegularOutput"
        ),

        code("notify-result", "Notification result", (1460, 300), NOTIFY_RESULT_JS),
        code("direct", "Direct reply", (1220, 520), DIRECT_REPLY_JS),

        node(
            "respond",
            "Respond to Webhook",
            "n8n-nodes-base.respondToWebhook",
            1.1,
            (2440, 300),
            {
                "respondWith": "json",
                "responseBody": "={{ { reply: $json.reply, action: $json.action, session_id: $json.session_id } }}",
                "options": {}
            }
        ),

        code("log-line", "Prepare log line", (2680, 300), LOG_LINE_JS),

        node(
            "log-file",
            "Append to conversations.jsonl",
            "n8n-nodes-base.readWriteFile",
            1.1,
            (2920, 300),
            {
                "operation": "write",
                "fileName": LOG_FILE,
                "dataPropertyName": "data",
                "options": {"append": True}
            }
        )
    ]

    def link(*targets):
        return {
            "main": [
                [
                    {"node": target, "type": "main", "index": 0}
                    for target in group
                ]
                for group in targets
            ]
        }

    connections = {
        "Webhook": link(["Prepare decision request"]),
        "Prepare decision request": link(["LLM: decide"]),
        "LLM: decide": link(["Parse decision"]),
        "Parse decision": link(["Which action?"]),
        "Which action?": link(
            ["Geocode city"],
            ["Send notification"],
            ["Direct reply"]
        ),
        "Geocode city": link(["Get weather"]),
        "Get weather": link(["Weather facts"]),
        "Weather facts": link(["LLM: phrase the answer"]),
        "LLM: phrase the answer": link(["Weather reply"]),
        "Weather reply": link(["Respond to Webhook"]),
        "Send notification": link(["Notification result"]),
        "Notification result": link(["Respond to Webhook"]),
        "Direct reply": link(["Respond to Webhook"]),
        "Respond to Webhook": link(["Prepare log line"]),
        "Prepare log line": link(["Append to conversations.jsonl"])
    }

    return {
        "name": "Voice Assistant",
        "nodes": nodes,
        "connections": connections,
        "active": False,
        "settings": {
            "executionOrder": "v1",
            "timezone": "Asia/Kolkata"
        },
        "pinData": {},
        "meta": {
            "templateCredsSetupCompleted": False
        }
    }


if __name__ == "__main__":
    out = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path(__file__).parent / "workflow" / "voice-assistant.workflow.json"
    )

    out.parent.mkdir(parents=True, exist_ok=True)

    workflow = build()

    out.write_text(
        json.dumps(workflow, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8"
    )

    print(f"Wrote {out} ({len(workflow['nodes'])} nodes)")
