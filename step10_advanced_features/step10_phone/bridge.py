"""The ONLY file that talks to your earlier steps. Match these to your /docs page."""
import io
import os

import httpx
from gtts import gTTS

from audio import any_to_mulaw


def api_url():
    return os.getenv("API_URL", "http://localhost:8000")


async def transcribe(wav):
    """Your Step 7 /transcribe endpoint."""
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(f"{api_url()}/transcribe", files={"file": ("speech.wav", wav, "audio/wav")})
        r.raise_for_status()
        return r.json()["text"]


async def chat(text, session_id):
    """Your Step 7/8 /chat endpoint (which calls n8n)."""
    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.post(f"{api_url()}/chat", json={"message": text, "session_id": session_id})
        r.raise_for_status()
        return r.json()["reply"]


def speak(text):
    """Text -> phone audio. Blocking, so the server runs it in a thread."""
    mp3 = io.BytesIO()
    gTTS(text, lang=os.getenv("PHONE_LANGUAGE", "en")).write_to_fp(mp3)
    return any_to_mulaw(mp3.getvalue())