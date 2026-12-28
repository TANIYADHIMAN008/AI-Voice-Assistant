# Step 10: Phone Call Integration with Barge-In

## Overview
This module integrates the AI voice assistant with phone calls using Twilio Media Streams. It supports real-time audio streaming, speech detection, and barge-in so callers can interrupt the assistant while it is speaking.

## Features
- Twilio Media Streams integration
- G.711 mu-law audio conversion (8 kHz)
- Speech detection and silence handling
- Caller allowlist validation
- Twilio webhook signature validation
- One-time WebSocket authentication token
- Barge-in support using media clearing and task cancellation
- Fake phone simulator for local testing

## Requirements
- Python 3.12+
- FFmpeg installed and available in PATH
- Step 7 FastAPI backend running on port 8000
- Dependencies installed from `requirements.txt`

## Setup

Activate the project's virtual environment, then install dependencies:

```powershell
python -m pip install -r requirements.txt
```

Configure `.env` with your local settings:

```env
API_URL=http://localhost:8000
PUBLIC_BASE_URL=http://localhost:8010
TWILIO_AUTH_TOKEN=test-secret
PHONE_ALLOWED_CALLERS=+919999999999
PHONE_LANGUAGE=en
```

Use test credentials only for local simulation. Never commit real credentials.

## Run the Step 10 Server

From this directory:

```powershell
uvicorn server:app --host 0.0.0.0 --port 8010
```

## Run the Fake Phone

Open another terminal, activate the same virtual environment, navigate to this directory, and run:

```powershell
python fake_phone.py
```

Use headphones to avoid audio feedback.

## Run Tests

```powershell
pytest -v
```

## Real Twilio Setup

For real phone calls, configure a Twilio phone number with the public HTTPS webhook URL:

`https://YOUR_PUBLIC_DOMAIN/twilio/voice`

The public WebSocket endpoint must also be reachable by Twilio. Configure your actual Twilio credentials and allowed caller numbers securely in your local environment.

## Notes
- The local fake-phone simulator does not prove that a real Twilio phone call works.
- The Step 7 backend must be running for transcription and chat integration.
- gTTS requires an internet connection during speech generation.
