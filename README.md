
# AI Voice Assistant — Mitra 🎙️

An AI-powered voice assistant built step by step using Python, Speech-to-Text, Text-to-Speech, Gemini AI, FastAPI, n8n automation, a Web UI, and a phone-call simulation.

The project demonstrates how a voice assistant can understand spoken input, generate intelligent responses, speak naturally, maintain conversation context, and support different interfaces.

## 🎥 Project Demo

- **Demo Video:** [Watch the AI Voice Assistant Demo](https://drive.google.com/file/d/1Jv5ATOJ-76cSfUO2KG7_9UBr3Q-TN6Sf/view?usp=sharing)
- **Complete Project Report (PDF):** [View Project Report](https://drive.google.com/file/d/14jdOLUESifKQJrsYBH1qtBSUf4Et_4gw/view?usp=sharing)
- **GitHub Repository:** [AI-Voice-Assistant](https://github.com/TANIYADHIMAN008/AI-Voice-Assistant)

---

## 🚀 Project Overview

Mitra is a Python-based AI Voice Assistant developed through 10 progressive steps.

It started with basic Text-to-Speech and Speech-to-Text functionality and gradually evolved into an AI-powered assistant with conversational memory, API integration, workflow automation, a web interface, and a simulated phone-call experience.

### ✨ Key Features

- Text-to-Speech in English and Hindi.
- Speech-to-Text for voice input.
- Rule-based responses.
- Gemini-powered conversational AI.
- Conversation memory.
- Multiple STT and TTS provider experiments.
- FastAPI backend with REST endpoints.
- n8n workflow automation.
- Browser-based voice assistant interface.
- Phone-call simulation.
- Barge-in handling tests.
- Conversation audio recording.
- Automated testing and logging.

---

## 🧩 Project Architecture

The following diagram illustrates the overall development and integration of the voice assistant.

```mermaid
flowchart TD
    A[User Voice Input] --> B[Speech-to-Text]
    B --> C[Voice Assistant Backend]
    C --> D[Rule-Based Processing]
    C --> E[Gemini AI]
    D --> F[Response Generation]
    E --> F
    F --> G[Text-to-Speech]
    G --> H[Audio Response]
    H --> I[User]

    C --> J[FastAPI Backend]
    J --> K[n8n Automation]
    J --> L[Web UI]
    J --> M[Phone Simulator]
```

---

## 📚 Project Development — 10 Steps

| Step | Component | Description |
|---|---|---|
| 1 | Text-to-Speech | Converted text into spoken audio using pyttsx3 and gTTS. |
| 2 | Speech-to-Text | Converted spoken input into text using SpeechRecognition. |
| 3 | Echo Bot | Combined STT and TTS to create a basic voice interaction loop. |
| 4 | Rule-Based Voice Agent | Implemented predefined responses for common user queries. |
| 5 | LLM Voice Agent | Integrated Gemini AI for intelligent conversations and memory. |
| 6 | Better STT & TTS | Explored and integrated improved speech recognition and speech generation options. |
| 7 | FastAPI Backend | Built API endpoints for chat, transcription, and speech generation. |
| 8 | n8n Integration | Connected the assistant with automation workflows. |
| 9 | Web UI | Created a browser-based interface for voice conversations. |
| 10 | Phone Integration | Developed a phone-call integration layer, local fake phone simulator, barge-in tests, and audio recording. |

---

## 🏗️ Detailed Architecture

### Voice Assistant Workflow

```mermaid
sequenceDiagram
    participant U as User
    participant STT as Speech-to-Text
    participant API as FastAPI Backend
    participant AI as Gemini AI
    participant TTS as Text-to-Speech

    U->>STT: Speak a message
    STT->>API: Send transcribed text
    API->>AI: Process user message
    AI-->>API: Generate response
    API->>TTS: Convert response into audio
    TTS-->>U: Play spoken response
```

### Step 10 — Phone Simulator Architecture

```mermaid
flowchart TD
    A[Fake Phone Simulator] --> B[Microphone Input]
    B --> C[Audio Processing]
    C --> D[Phone Server - Port 8010]
    D --> E[Audio Bridge]
    E --> F[FastAPI Backend - Port 8000]
    F --> G[Speech-to-Text]
    G --> H[Gemini AI]
    H --> I[Text-to-Speech]
    I --> J[Audio Response]
    J --> K[Fake Phone Speaker]

    B --> L[Caller Audio Recording]
    J --> M[Mitra Audio Recording]
    L --> N[Combined Conversation WAV]
    M --> N
```

---

## 🛠️ Technology Stack

| Category | Technologies |
|---|---|
| Programming Language | Python |
| Speech-to-Text | SpeechRecognition, Google Web Speech API |
| Text-to-Speech | pyttsx3, gTTS |
| AI / LLM | Google Gemini |
| Backend | FastAPI |
| API Testing | Swagger UI, Pytest |
| Automation | n8n |
| Frontend | HTML, CSS, JavaScript |
| Real-Time Communication | WebSocket |
| Telephony Integration | Twilio integration code and local simulator |
| Audio Processing | PyAudio, audioop |
| Version Control | Git, GitHub |

---

## 📂 Project Structure

```text
AI-Voice-Assistant/
│
├── step1_tts/
│
├── step2_stt/
│
├── step3_echo_bot/
│
├── step4_rule_based_agent/
│
├── step5_llm_voice_agent/
│
├── step6_better_stt_tts/
│
├── step7_fastapi/
│
├── step8_n8n/
│
├── step9_web_ui/
│
├── step10_advanced_features/
│   └── step10_phone/
│       ├── server.py
│       ├── audio.py
│       ├── bridge.py
│       ├── fake_phone.py
│       ├── test_phone.py
│       ├── requirements.txt
│       └── README.md
│
└── README.md
```

*Note: The structure above illustrates the project's step-wise organization.*

---

## 📞 Step 10 — Phone Integration, Barge-In & Recording

Step 10 introduces a phone integration layer with a local fake phone simulator.

The simulator captures microphone input, communicates with the phone server, receives the assistant's audio response, and plays it through the selected speaker.

### Implemented Features

- Local fake phone-call simulation.
- Audio input and output processing.
- Integration with the Step 7 FastAPI backend.
- Audio streaming bridge.
- Barge-in handling logic.
- Automated tests for phone audio processing.
- Caller and assistant audio recording.
- Combined conversation recording.

### 🎧 Recording Feature

The simulator saves three WAV recordings:

```text
step10_phone/
└── recordings/
    ├── caller_mic.wav
    ├── mitra_reply.wav
    └── phone_conversation.wav
```

| Recording | Description |
|---|---|
| `caller_mic.wav` | Records the caller's microphone audio. |
| `mitra_reply.wav` | Records Mitra's spoken response. |
| `phone_conversation.wav` | Combines caller and assistant audio into a stereo recording. |

The combined recording contains:
- Left channel: Caller audio.
- Right channel: Mitra's response.

**Important:** The local fake phone simulator has been tested. The Twilio integration code is implemented, but a real Twilio phone call has not been tested. The project should therefore be considered a tested local simulation, not a verified live Twilio deployment.

---

## ⚙️ Running the Project

### 1. Clone the Repository

```bash
git clone https://github.com/TANIYADHIMAN008/AI-Voice-Assistant.git

cd AI-Voice-Assistant
```

### 2. Create a Virtual Environment

```bash
python -m venv .venv
```

Activate it on Windows:

```powershell
.venv\Scripts\activate
```

### 3. Install Dependencies

Install the requirements for the individual step you want to run.

For Step 10:

```bash
cd step10_advanced_features/step10_phone

pip install -r requirements.txt
```

### 4. Configure Environment Variables

Create or configure the required `.env` file with the API credentials needed by the selected component.

Do not upload API keys or secrets to GitHub.

### 5. Start the FastAPI Backend

From the Step 7 backend directory, start the backend using its configured application module.

Example:

```bash
uvicorn voice_api.main:app --host 0.0.0.0 --port 8000
```

### 6. Start the Step 10 Phone Server

From the Step 10 phone directory:

```bash
uvicorn server:app --host 0.0.0.0 --port 8010
```

### 7. Start the Fake Phone Simulator

Open another terminal in the Step 10 phone directory:

```bash
python fake_phone.py
```

The simulator can then be used to test the local phone interaction.

### 8. Open API Documentation

Visit:

```text
http://localhost:8010/docs
```

For the Step 7 backend:

```text
http://localhost:8000/docs
```

---

## 🧪 Testing

Automated tests were executed for the Step 10 phone integration.

Command:

```bash
pytest -v
```

**Test results: 5 passed**

| Test | Purpose |
|---|---|
| `test_mulaw_round_trip` | Tests μ-law audio conversion. |
| `test_sentence_found_after_pause` | Tests sentence detection after a pause. |
| `test_noisy_line_is_learned` | Tests noisy audio-line handling. |
| `test_bad_signature_rejected` | Tests invalid signature rejection. |
| `test_full_call_with_barge_in` | Tests the simulated call flow and barge-in behavior. |

---

## 🔐 Security

- API keys are stored in environment variables.
- Sensitive `.env` files should not be committed.
- Credentials should never be shared publicly.
- Production telephony deployment requires additional configuration and live testing.

---

## 🎯 Learning Outcomes

Through this project, I gained practical experience in:

- Building speech-based applications with Python.
- Working with speech recognition and speech synthesis.
- Integrating LLMs into conversational applications.
- Developing REST APIs using FastAPI.
- Connecting backend services with automation workflows.
- Creating browser-based interfaces.
- Processing and recording audio.
- Understanding real-time voice interaction.
- Writing automated tests with Pytest.
- Managing code and project development using Git and GitHub.

---

## 👩‍💻 Author

**Taniya Dhiman**

Computer Science Student | Python Developer | AI & Automation Enthusiast

- GitHub: [TANIYADHIMAN008](https://github.com/TANIYADHIMAN008)
- Project: [AI Voice Assistant — Mitra](https://github.com/TANIYADHIMAN008/AI-Voice-Assistant)

---

⭐ If you find this project interesting, feel free to explore the repository!
