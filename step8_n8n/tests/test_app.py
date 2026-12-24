"""The step 7 API with /chat routed through n8n."""
import pytest

from conftest import N8nError, N8nReply, N8nSettings
from n8n_api.app import create_app
from voice_api.config import ConfigError


def error_code(response):
    return response.json()["error"]["code"]


def test_chat_goes_through_n8n_and_returns_the_action(client, fake_n8n):
    fake_n8n.script = [N8nReply("It is 31 degrees in Mumbai.", "get_weather")]
    response = client.post("/chat", json={"message": "weather in Mumbai", "session_id": "s1"})
    assert response.status_code == 200
    body = response.json()
    assert body["reply"] == "It is 31 degrees in Mumbai." and body["action"] == "get_weather"
    assert body["model"] == "n8n workflow" and body["new_session"] is True and body["messages_in_memory"] == 2
    assert fake_n8n.calls == [{"session_id": "s1", "message": "weather in Mumbai", "history": []}]


def test_memory_is_kept_by_the_api_and_sent_to_n8n(client, fake_n8n):
    first = client.post("/chat", json={"message": "What is the capital of France?"}).json()
    client.post("/chat", json={"message": "And its population?", "session_id": first["session_id"]})
    second_call = fake_n8n.calls[1]
    assert second_call["history"] == [{"role": "user", "content": "What is the capital of France?"},
                                      {"role": "assistant", "content": "n8n reply 1"}]
    assert second_call["message"] == "And its population?"


def test_failed_turn_is_not_remembered(client, fake_n8n):
    fake_n8n.script = [N8nError(502, "n8n_workflow_error", "boom"), N8nReply("ok", "none")]
    failed = client.post("/chat", json={"message": "hi", "session_id": "s"})
    assert failed.status_code == 502 and error_code(failed) == "n8n_workflow_error"
    assert failed.json()["error"]["request_id"] == failed.headers["X-Request-ID"]
    assert client.get("/sessions/s").json()["messages"] == []           # nothing stored for the failed turn
    ok = client.post("/chat", json={"message": "hi", "session_id": "s"}).json()
    assert ok["messages_in_memory"] == 2 and fake_n8n.calls[-1]["history"] == []


def test_timeout_is_a_504(client, fake_n8n):
    fake_n8n.script = [N8nError(504, "n8n_timeout", "too slow")]
    response = client.post("/chat", json={"message": "hi"})
    assert response.status_code == 504 and error_code(response) == "n8n_timeout"


def test_validation_and_access_key_still_apply(make_client):
    client = make_client(access_key="s3cret")
    assert client.post("/chat", json={"message": "hi"}).status_code == 401
    assert client.post("/chat", json={"message": "   "}, headers={"X-API-Key": "s3cret"}).status_code == 422
    assert client.post("/chat", json={"message": "hi"}, headers={"X-API-Key": "s3cret"}).status_code == 200
    assert client.get("/n8n/status").status_code == 401


def test_without_n8n_chat_falls_back_to_the_direct_llm(make_client):
    client = make_client(with_n8n=False)
    body = client.post("/chat", json={"message": "hi"}).json()
    assert body["reply"] == "direct LLM reply" and "action" not in body
    status = client.get("/n8n/status").json()
    assert status["configured"] is False and "N8N_WEBHOOK_URL" in status["detail"]


def test_n8n_status(client):
    assert client.get("/n8n/status").json() == {"configured": True, "n8n": "http://n8n.test", "reachable": True}


def test_other_step7_endpoints_are_untouched(client):
    assert client.get("/health").status_code == 200
    schema = client.get("/openapi.json").json()
    assert {"/chat", "/transcribe", "/speak", "/n8n/status", "/health"} <= set(schema["paths"])
    chat_schema = schema["components"]["schemas"]["N8nChatResponse"]
    assert "action" in chat_schema["properties"]
    assert len([p for p in schema["paths"] if p == "/chat"]) == 1        # replaced, not duplicated


@pytest.mark.parametrize("env,words", [
    ({"N8N_WEBHOOK_URL": "localhost:5678/x"}, "http"),
    ({"N8N_TIMEOUT_SECONDS": "abc"}, "N8N_TIMEOUT_SECONDS"),
    ({"N8N_TIMEOUT_SECONDS": "0"}, "greater than 0"),
])
def test_invalid_n8n_settings(env, words):
    with pytest.raises(ConfigError) as err:
        N8nSettings.from_env(env)
    assert words in str(err.value)


def test_n8n_settings_from_env():
    s = N8nSettings.from_env({"N8N_WEBHOOK_URL": " http://n8n:5678/webhook/x ", "N8N_WEBHOOK_SECRET": "k",
                              "N8N_TIMEOUT_SECONDS": "30"})
    assert (s.webhook_url, s.secret, s.timeout) == ("http://n8n:5678/webhook/x", "k", 30.0)
    assert N8nSettings.from_env({}) == N8nSettings(None, None, 60.0)