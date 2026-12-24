"""Fixtures: the app is built with a fake n8n and a fake LLM, so no n8n / keys / internet are needed."""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import n8n_api  # noqa: E402,F401  (puts step7_api on the path)
from voice_api.config import Settings  # noqa: E402
from voice_api.services import Services  # noqa: E402
from n8n_api.app import N8nSettings, create_app  # noqa: E402
from n8n_api.n8n_client import N8nClient, N8nError, N8nReply  # noqa: E402


class FakeN8n:
    """Stands in for N8nClient: records calls, returns scripted replies or raises."""
    webhook_url = "http://n8n.test/webhook/voice-assistant"
    origin = "http://n8n.test"

    def __init__(self):
        self.calls, self.script = [], []

    def chat(self, session_id, message, history):
        self.calls.append({"session_id": session_id, "message": message, "history": history})
        item = self.script.pop(0) if self.script else N8nReply(f"n8n reply {len(self.calls)}", "none")
        if isinstance(item, Exception):
            raise item
        return item

    def status(self):
        return {"reachable": True}


class FakeLLM:
    def reply(self, messages, system):
        return "direct LLM reply"


@pytest.fixture
def fake_n8n():
    return FakeN8n()


@pytest.fixture
def make_client(fake_n8n):
    def build(with_n8n=True, **settings):
        cfg = Settings(**{"llm_provider": "fake", "llm_model": "m", **settings})
        services = Services(cfg, llm_client=FakeLLM())
        app = create_app(cfg, services, n8n=fake_n8n if with_n8n else None, n8n_settings=N8nSettings(), load_env=False)
        return TestClient(app, raise_server_exceptions=False)
    return build


@pytest.fixture
def client(make_client):
    return make_client()