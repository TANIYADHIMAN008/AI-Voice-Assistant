"""Fixtures: the real app with a fake n8n, STT and TTS, so no n8n / keys / internet / microphone are needed."""
import base64
import io
import sys
import wave
from array import array
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import web_ui  # noqa: E402,F401  (puts step 8 on the path)
import n8n_api  # noqa: E402,F401  (puts step 7 on the path)
import voice_api  # noqa: E402,F401  (puts steps 1, 2, 5, 6 on the path)
import providers  # noqa: E402  (step 6)
from n8n_api.app import N8nSettings  # noqa: E402
from n8n_api.n8n_client import N8nError, N8nReply  # noqa: E402
from voice_api.config import Settings  # noqa: E402
from voice_api.services import Services  # noqa: E402
from web_ui.app import create_app  # noqa: E402


class FakeN8n:
    webhook_url, origin = "http://n8n.test/webhook/voice-assistant", "http://n8n.test"

    def __init__(self):
        self.calls, self.script = [], []

    def chat(self, session_id, message, history):
        self.calls.append({"session_id": session_id, "message": message, "history": history})
        item = self.script.pop(0) if self.script else N8nReply("Paris is the capital of France. It has about two million people.", "none")
        if isinstance(item, Exception):
            raise item
        return item

    def status(self):
        return {"reachable": True}


class FakeLLM:
    def reply(self, messages, system):
        return "direct LLM reply"


class FakeSTT(providers.STTProvider):
    name = label = "fake-stt"

    def __init__(self):
        self.calls, self.answer = [], "hello world"

    def transcribe(self, audio, language):
        self.calls.append((audio, language))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class FakeTTS(providers.TTSProvider):
    name = label = "fake-tts"

    def __init__(self):
        self.calls, self.fail = [], None

    def synthesize(self, text, lang):
        self.calls.append((text, lang))
        if self.fail:
            raise self.fail
        return f"AUDIO[{text}]".encode("utf-8"), "mp3"


def wav_b64(seconds=1.0) -> str:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(array("h", [0, 500, -500, 0] * int(16000 * seconds / 4)).tobytes())
    return base64.b64encode(buf.getvalue()).decode()


@pytest.fixture
def fakes():
    return type("Fakes", (), {"n8n": FakeN8n(), "stt": FakeSTT(), "tts": FakeTTS()})()


@pytest.fixture
def make_client(fakes):
    def build(with_n8n=True, tts=True, **settings):
        cfg = Settings(**{"llm_provider": "fake", "llm_model": "m", "stt_provider": "fake-stt", **settings})
        services = Services(cfg, llm_client=FakeLLM(), stt_providers={"fake-stt": fakes.stt},
                            tts_provider=fakes.tts if tts else None)
        app = create_app(cfg, services, n8n=fakes.n8n if with_n8n else None, n8n_settings=N8nSettings(), load_env=False)
        return TestClient(app, raise_server_exceptions=False)
    return build


@pytest.fixture
def client(make_client):
    return make_client()


def read_until(ws, *stop_types, limit=30):
    """Receive events up to and including the first one whose type is in stop_types."""
    events = []
    for _ in range(limit):
        event = ws.receive_json()
        events.append(event)
        if event["type"] in stop_types:
            return events
    raise AssertionError(f"never saw {stop_types}; got {[e['type'] for e in events]}")


def types(events):
    return [e["type"] for e in events]