"""Tests. No Twilio account, mic or internet needed."""
import array
import base64
import json
import math

from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

import bridge
import server
from audio import DECODE, SpeechDetector, mulaw_to_pcm, pcm_to_mulaw


def sound(ms, amplitude):
    pcm = array.array("h", (int(amplitude * math.sin(i * 0.25)) for i in range(8 * ms))).tobytes()
    data = pcm_to_mulaw(pcm)
    return [data[i:i + 160] for i in range(0, len(data), 160)]


def sentences(detector, frames):
    return [s for s in map(detector.feed, frames) if s]


def test_mulaw_round_trip():
    for code in range(256):
        again = pcm_to_mulaw(mulaw_to_pcm(bytes([code])))[0]
        assert DECODE[again] == DECODE[code]


def test_sentence_found_after_pause():
    assert len(sentences(SpeechDetector(), sound(500, 30) + sound(1500, 6000) + sound(1000, 30))) == 1


def test_noisy_line_is_learned():
    d = SpeechDetector(threshold=100)
    sentences(d, sound(2000, 400))
    assert sentences(d, sound(2000, 400)) == []
    assert len(sentences(d, sound(1000, 6000) + sound(1000, 400))) == 1


def test_bad_signature_rejected(monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "secret")
    assert TestClient(server.app).post("/twilio/voice", data={"From": "+1"}).status_code == 403


def test_full_call_with_barge_in(monkeypatch):
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://x.example")
    monkeypatch.setenv("PHONE_ALLOWED_CALLERS", "+15550001111")

    async def fake_transcribe(wav):
        return "what time is it"

    async def fake_chat(text, session_id):
        return "It is noon."

    monkeypatch.setattr(bridge, "transcribe", fake_transcribe)
    monkeypatch.setattr(bridge, "chat", fake_chat)
    monkeypatch.setattr(bridge, "speak", lambda text: b"\xff" * 8000)

    client = TestClient(server.app)
    form = {"From": "+15550001111", "CallSid": "CA1"}
    sig = RequestValidator("secret").compute_signature("https://x.example/twilio/voice", form)
    reply = client.post("/twilio/voice", data=form, headers={"X-Twilio-Signature": sig})
    token = reply.text.split('value="')[1].split('"')[0]

    with client.websocket_connect("/twilio/stream") as ws:
        ws.send_text(json.dumps({"event": "start", "start": {
            "streamSid": "MZ1", "callSid": "CA1", "customParameters": {"token": token}}}))
        assert [ws.receive_json()["event"] for _ in range(2)] == ["media", "mark"]   # greeting
        for frame in sound(1000, 6000) + sound(1000, 30):     # talk over the greeting
            ws.send_text(json.dumps({"event": "media", "media": {"payload": base64.b64encode(frame).decode()}}))
        assert [ws.receive_json()["event"] for _ in range(3)] == ["clear", "media", "mark"]
        ws.send_text(json.dumps({"event": "stop"}))