# Step 4 – Rule-Based Voice Agent

A bilingual voice assistant that listens to spoken commands, identifies the user's intent using keyword and phrase matching, and responds aloud in English or Hindi.

This step uses a **rule-based approach** without an LLM. LLM integration will be implemented in Step 5.

## Architecture

```text
Microphone
    |
    v
Speech-to-Text (STT)
    |
    v
Rule-Based Agent (intents.py)
    |
    v
Text Response
    |
    v
Text-to-Speech (TTS)
    |
    v
Speaker
```

The agent reuses the speech recognition and text-to-speech components developed in Steps 1–3.

## Folder Structure

```text
voice-agent/
|
├── step1_tts/
|
├── step2_stt/
|
├── step3_echo_bot/
|
└── step4_rule_based_agent/
    |
    ├── voice_agent.py
    ├── intents.py
    ├── weather.py
    ├── requirements.txt
    ├── README.md
    |
    └── tests/
        ├── test_intents.py
        ├── test_weather.py
        └── test_voice_agent.py
```

**Main files:**

- `voice_agent.py` – Handles microphone input, conversation flow, and voice output.
- `intents.py` – Contains intent definitions, keyword matching, and response handlers.
- `weather.py` – Fetches current weather information using the Open-Meteo API.
- `requirements.txt` – Lists the Python dependencies.
- `tests/` – Contains automated tests for intents, weather, and voice-agent behaviour.

## Requirements

- Python 3.10 or later
- Microphone for voice interaction
- Internet connection for Google Speech Recognition, gTTS, and live weather information
- Working audio output device

For microphone functionality on Windows, PyAudio must be installed correctly.

## Installation and Setup

Run the following commands from the **main repository root** (`voice-agent/`).

### 1. Create a virtual environment

```bash
python -m venv .venv
```

### 2. Activate the virtual environment

**Windows PowerShell:**

```powershell
.venv\Scripts\Activate.ps1
```

**Windows Command Prompt:**

```cmd
.venv\Scripts\activate.bat
```

**Linux / macOS:**

```bash
source .venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r step4_rule_based_agent/requirements.txt
```

For additional audio setup information, refer to the READMEs in Steps 1 and 2.

## Running the Voice Agent

All commands below should be executed from the main repository root.

### English voice mode

```bash
python step4_rule_based_agent/voice_agent.py
```

### Hindi voice mode

```bash
python step4_rule_based_agent/voice_agent.py --lang hi
```

### Set a default city for weather queries

```bash
python step4_rule_based_agent/voice_agent.py --city Mumbai
```

### Text mode (without microphone)

```bash
python step4_rule_based_agent/voice_agent.py --text
```

### Text mode without audio output

```bash
python step4_rule_based_agent/voice_agent.py --text --mute
```

### Test the intent-matching module independently

```bash
python step4_rule_based_agent/intents.py "what time is it"
```

## Supported Commands

The agent supports 10 categories of commands in English and Hindi.

| No. | Intent | English Examples | Hindi Examples |
|---|---|---|---|
| 1 | Greeting | hello, good morning | नमस्ते, हेलो |
| 2 | How are you | how are you | आप कैसे हैं, क्या हाल |
| 3 | Name | what is your name, who are you | तुम्हारा नाम क्या है |
| 4 | Time | what time is it | समय क्या हुआ है, कितने बजे हैं |
| 5 | Date / Day | what is the date today, what day is it | आज की तारीख क्या है, आज कौन सा दिन है |
| 6 | Weather | weather in Mumbai, is it raining | दिल्ली का मौसम कैसा है |
| 7 | Joke | tell me a joke, make me laugh | एक चुटकुला सुनाओ |
| 8 | Calculator | what is 5 plus 3, 12 times 7 | 5 जोड़ 3, 6 गुणा 2 |
| 9 | Coin Flip | flip a coin, heads or tails | सिक्का उछालो |
| 10 | Help | help, what can you do | मदद करो |

The assistant also supports exit commands such as `exit`, `एग्जिट`, and `बंद करो`.

If a command is not recognised, the agent responds with a polite fallback message.

Responses are generated in the language detected from the user's sentence.

**Note:** For calculator commands, use clearly spoken numbers and operators. For example, say "5 plus 3". The Google speech recogniser may convert spoken numbers into digits.

## How Intent Matching Works

The intent-matching logic is implemented in `intents.py`. It uses the following process:

### 1. Text Normalisation

- Converts text to lowercase.
- Removes punctuation.
- Normalises Hindi text by removing the nukta dot, allowing spelling variations such as `ज़` and `ज` to match.

### 2. Keyword and Phrase Matching

Each intent contains English and Hindi keywords or phrases.

Whole-word matching is used to avoid incorrect matches. For example, the keyword `hi` should not match inside the word `this`.

### 3. Intent Scoring

The agent assigns scores to matching keywords based on the number of words in the matched phrase.

More specific phrases receive higher scores.

For example:

- `hello` receives a score of 1.
- `how are you` receives a score of 3.

The calculator also receives an additional score when a mathematical expression is detected.

### 4. Intent Selection

The agent selects the intent with the highest score.

- The highest-scoring intent wins.
- Ties are resolved using the order of intents.
- If no keyword matches, the agent uses a fallback response.

### 5. Response Generation

Each intent has a handler function that generates an appropriate response.

Time, random values, and weather services are injected through a `Context` object. This makes the intent logic easier to test and allows deterministic tests without requiring internet access.

## Weather Integration

The weather functionality is implemented in `weather.py` using the Open-Meteo API.

Features include:

- City-based weather lookup.
- Current temperature in Celsius.
- Weather condition descriptions.
- English and Hindi weather descriptions.
- City-not-found and network-error handling.

Example command:

```text
weather in Mumbai
```

Example response:

```text
In Mumbai it is 30 degrees Celsius.
Conditions are partly cloudy.
```

Live weather queries require an internet connection.

## Error Handling

The agent includes error handling to prevent common problems from stopping the conversation.

- **Weather errors:** Network problems or unknown cities produce a spoken apology instead of crashing the agent.
- **Handler errors:** Unexpected errors inside an intent handler are caught and handled with a fallback response.
- **Silence:** The agent handles situations where no speech is detected.
- **Unclear speech:** The agent provides a response when speech cannot be understood.
- **Speech recognition errors:** Recognition and service errors are handled without unnecessarily terminating the conversation.
- **TTS errors:** A text-to-speech failure does not stop the conversation loop.
- **Keyboard interruption:** Pressing `Ctrl+C` allows the user to stop the agent safely.

## Testing

Automated tests are included for all three main components:

- `test_intents.py` – Tests intent recognition, keyword matching, calculations, and response generation.
- `test_weather.py` – Tests weather responses, unknown cities, network errors, and weather descriptions.
- `test_voice_agent.py` – Tests conversation flow, Hindi sessions, fallback behaviour, and error handling.

Run the tests from the main repository root:

```bash
python -m pytest step4_rule_based_agent/tests -v
```

Or use quiet mode:

```bash
python -m pytest step4_rule_based_agent/tests -q
```

**Verified test result:**

```text
77 passed, 2 warnings in 1.91s
```

The two warnings are Python deprecation warnings from dependencies (`aifc` and `audioop`). They did not cause any test failures.

The automated tests use mocks for external services and audio-related components where needed. Therefore, the test suite does not require a microphone or live weather access.

## Windows Hindi Encoding Tip

If Hindi characters appear as `????` in the Windows terminal, run:

```powershell
chcp 65001
```

The script also configures standard output for UTF-8.

## Step 4 Completion

The following functionality has been implemented and tested:

- Bilingual English and Hindi voice interaction.
- Speech-to-text integration.
- Rule-based intent recognition.
- Text-to-speech responses.
- Time and date queries.
- Weather lookup using Open-Meteo.
- Calculator and coin-flip commands.
- Joke, greeting, and help commands.
- Error handling and fallback responses.
- Automated test coverage.

**Step 4 – Rule-Based Voice Agent completed successfully.**

The next stage is **Step 5 – LLM Voice Agent**, which will introduce language-model-based responses.