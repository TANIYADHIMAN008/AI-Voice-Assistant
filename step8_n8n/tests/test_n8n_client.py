"""N8nClient tests: the HTTP layer is replaced by a fake."""
import pytest
import requests

from conftest import N8nClient, N8nError


class FakeResponse:
    def __init__(self, status=200, json_data=None):
        self.status_code, self._json = status, json_data

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


class FakeHttp:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.posts, self.gets = response, error, [], []

    def post(self, url, json=None, headers=None, timeout=None):
        self.posts.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        if self.error:
            raise self.error
        return self.response

    def get(self, url, timeout=None):
        self.gets.append(url)
        if self.error:
            raise self.error
        return self.response


URL = "http://localhost:5678/webhook/voice-assistant"


def client(response=None, error=None, secret="s3cret"):
    http = FakeHttp(response, error)
    return N8nClient(URL, secret, timeout=7, http=http), http


def test_sends_transcript_history_and_secret_and_parses_reply():
    c, http = client(FakeResponse(json_data={"reply": " It is sunny. ", "action": "get_weather", "session_id": "s1"}))
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
    result = c.chat("s1", "weather?", history)
    assert (result.reply, result.action) == ("It is sunny.", "get_weather")
    post = http.posts[0]
    assert post["url"] == URL and post["timeout"] == 7
    assert post["json"] == {"session_id": "s1", "message": "weather?", "history": history}
    assert post["headers"]["X-Webhook-Secret"] == "s3cret"


def test_no_secret_header_when_not_configured():
    c, http = client(FakeResponse(json_data={"reply": "ok"}), secret=None)
    c.chat("s", "hi", [])
    assert "X-Webhook-Secret" not in http.posts[0]["headers"]


def test_missing_action_defaults_to_none():
    c, _ = client(FakeResponse(json_data={"reply": "ok"}))
    assert c.chat("s", "hi", []).action == "none"


@pytest.mark.parametrize("response,status,code,words", [
    (FakeResponse(403), 502, "n8n_auth_failed", "webhook secret"),
    (FakeResponse(401), 502, "n8n_auth_failed", "webhook secret"),
    (FakeResponse(404, {"message": "not registered", "hint": "Publish the workflow first."}), 502,
     "n8n_webhook_not_found", "Publish the workflow first."),
    (FakeResponse(404), 502, "n8n_webhook_not_found", "/webhook/ (production)"),
    (FakeResponse(500, {"message": "Error in workflow"}), 502, "n8n_workflow_error", "Executions"),
    (FakeResponse(418), 502, "n8n_error", "418"),
    (FakeResponse(200, None), 502, "n8n_bad_reply", "reply"),
    (FakeResponse(200, {"action": "none"}), 502, "n8n_bad_reply", "reply"),
    (FakeResponse(200, {"reply": "  "}), 502, "n8n_bad_reply", "reply"),
    (FakeResponse(200, ["not", "a", "dict"]), 502, "n8n_bad_reply", "reply"),
])
def test_bad_answers_become_clear_errors(response, status, code, words):
    c, _ = client(response)
    with pytest.raises(N8nError) as err:
        c.chat("s", "hi", [])
    assert (err.value.status, err.value.code) == (status, code) and words in err.value.message


@pytest.mark.parametrize("error,status,code", [
    (requests.ConnectionError("refused"), 502, "n8n_unreachable"),
    (requests.ConnectTimeout("slow connect"), 502, "n8n_unreachable"),   # both ConnectionError and Timeout
    (requests.ReadTimeout("slow workflow"), 504, "n8n_timeout"),
    (requests.RequestException("weird"), 502, "n8n_unreachable"),
])
def test_network_problems(error, status, code):
    c, _ = client(error=error)
    with pytest.raises(N8nError) as err:
        c.chat("s", "hi", [])
    assert (err.value.status, err.value.code) == (status, code)


def test_status_uses_healthz():
    c, http = client(FakeResponse(200, {"status": "ok"}))
    assert c.status() == {"reachable": True} and http.gets == ["http://localhost:5678/healthz"]
    c, _ = client(error=requests.ConnectionError("down"))
    assert c.status()["reachable"] is False