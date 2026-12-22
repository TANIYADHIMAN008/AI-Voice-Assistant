"""Shared fixtures: the app is built with fake LLM / STT / TTS, so no keys or internet are needed."""
import sys
from pathlib import Path
from array import array
import io
import wave

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from voice_api.config import Settings  # noqa: E402  (importing voice_api puts steps 1, 2, 5, 6 on the path)
from voice_api.main import create_app  # noqa: E402
from voice_api.services import Services  # noqa: E402
import providers  # noqa: E402  (step 6)


class FakeLLM:
    """Replies 'reply N' and records exactly what it was sent."""

    def __init__(self):
        self.calls, self.errors = [], []

    def reply(self, messages, system):
        self.calls.append((list(messages), system))
        if self.errors:
            raise self.errors.pop(0)
        return f"reply {len(self.calls)}"


class FakeSTT(providers.STTProvider):
    name = label = "fake-stt"
    price_per_min = 0.006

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
        self.calls = []

    def synthesize(self, text, lang):
        self.calls.append((text, lang))
        return b"MP3-BYTES", "mp3"


def wav_bytes(seconds=1.0, rate=16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(array("h", [0, 500, -500, 0] * int(rate * seconds / 4)).tobytes())
    return buf.getvalue()


@pytest.fixture
def fakes():
    return type("Fakes", (), {"llm": FakeLLM(), "stt": FakeSTT(), "tts": FakeTTS()})()


@pytest.fixture
def make_client(fakes):
    def build(**settings):
        cfg = Settings(**{"llm_provider": "fake", "llm_model": "fake-model", "stt_provider": "fake-stt", **settings})
        services = Services(cfg, llm_client=fakes.llm, stt_providers={"fake-stt": fakes.stt}, tts_provider=fakes.tts)
        app = create_app(cfg, services, load_env=False)
        return TestClient(app, raise_server_exceptions=False), services
    return build


@pytest.fixture
def client(make_client):
    return make_client()[0]