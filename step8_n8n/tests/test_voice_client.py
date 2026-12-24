"""Voice client tests: fake API and fake microphone."""
import pytest
import requests

import voice_client as vc


class FakeResponse:
    def __init__(self, status=200, json_data=None, content=b"", content_type="application/json"):
        self.status_code, self._json, self.content = status, json_data, content
        self.headers = {"content-type": content_type}

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


class FakeHttp:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def request(self, method, url, headers=None, timeout=None, **kwargs):
        path = url.split("8000", 1)[1]
        self.calls.append((method, path, headers, kwargs))
        result = self.routes[path]
        if isinstance(result, Exception):
            raise result
        return result.pop(0) if isinstance(result, list) else result


@pytest.mark.parametrize("text,expected", [
    ("exit", True), ("Exit.", True), ("exit you can leave", True), ("बंद", True), ("please quit", True),
    ("I want to exit the building", False), ("hello", False), ("", False),
])
def test_wants_to_exit(text, expected):
    assert vc.wants_to_exit(text) is expected


def make_api(routes, key=None):
    http = FakeHttp(routes)
    return vc.ApiClient("http://localhost:8000/", key, http=http), http


def test_api_calls_send_key_and_parse_answers():
    api, http = make_api({
        "/transcribe": FakeResponse(json_data={"text": "hello"}),
        "/chat": FakeResponse(json_data={"session_id": "s1", "reply": "Hi!", "action": "none"}),
        "/speak": FakeResponse(content=b"MP3", content_type="audio/mpeg")}, key="K")
    assert api.transcribe(b"RIFF", "hi") == "hello"
    assert api.chat("hello", None)["session_id"] == "s1"
    assert api.chat("again", "s1")
    assert api.speak("Hi!") == (b"MP3", "mp3")
    method, path, headers, kwargs = http.calls[0]
    assert (method, path, headers) == ("POST", "/transcribe", {"X-API-Key": "K"}) and kwargs["data"] == {"language": "hi"}
    assert http.calls[1][3]["json"] == {"message": "hello"}                  # no session yet
    assert http.calls[2][3]["json"] == {"message": "again", "session_id": "s1"}


def test_api_errors_are_readable():
    error = {"error": {"code": "n8n_unreachable", "message": "Cannot reach n8n", "request_id": "x"}}
    api, _ = make_api({"/chat": FakeResponse(502, error), "/speak": FakeResponse(500, None),
                       "/transcribe": requests.ConnectionError("down")})
    with pytest.raises(vc.ClientError) as err:
        api.chat("hi", None)
    assert err.value.code == "n8n_unreachable" and "Cannot reach n8n" in str(err.value)
    with pytest.raises(vc.ClientError) as err:
        api.speak("hi")
    assert err.value.code == "http_error"
    with pytest.raises(vc.ClientError) as err:
        api.transcribe(b"x", "en")
    assert err.value.code == "unreachable"


def run_client(heard, chat_results, play=None, **kwargs):
    lines, queue = [], list(heard)

    def hear():
        item = queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    class Api:
        def __init__(self):
            self.chats, self.spoken = [], []

        def chat(self, text, session_id):
            self.chats.append((text, session_id))
            result = chat_results.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

        def speak(self, text):
            self.spoken.append(text)
            return b"AUDIO", "mp3"

    api = Api()
    client = vc.VoiceClient(api, hear, play, out=lines.append, **kwargs)
    return client, api, lines


def test_conversation_keeps_the_session_and_shows_the_n8n_action():
    played = []
    client, api, lines = run_client(
        ["send a message to my team", "thanks", "exit"],
        [{"session_id": "s1", "reply": "Done, I sent that.", "action": "send_message"},
         {"session_id": "s1", "reply": "Welcome!", "action": "none"}],
        play=lambda audio, ext: played.append((audio, ext)))
    assert client.run() == 0
    assert api.chats == [("send a message to my team", None), ("thanks", "s1")]
    assert "  [n8n action: send_message]" in lines and "  [n8n action: none]" not in lines
    assert "Bot: Done, I sent that." in lines and played == [(b"AUDIO", "mp3")] * 2


def test_no_speech_and_api_errors_do_not_stop_the_loop():
    client, api, lines = run_client(
        [vc.ClientError("nothing", "no_speech_recognized"), vc.ClientError("stt down", "stt_error"), None, "hello", "quit"],
        [vc.ClientError("n8n is down", "n8n_unreachable"), {"session_id": "s", "reply": "Hi", "action": "none"}],
        play=None)
    assert client.run() == 0
    assert "  (I did not catch that)" in lines and any("stt down" in l for l in lines)
    assert any("n8n is down" in l for l in lines) and api.chats[-1][0] == "hello" and api.spoken == []


def test_typed_mode_does_not_echo_and_eof_ends():
    client, _, lines = run_client(["hi", EOFError()], [{"session_id": "s", "reply": "Hello", "action": "none"}],
                                  echo_input=False)
    assert client.run() == 0 and "You: hi" not in lines


def test_speech_failure_is_reported_but_not_fatal():
    client, api, lines = run_client(["hi", "exit"], [{"session_id": "s", "reply": "Hello", "action": "none"}],
                                    play=lambda a, e: None)
    api.speak = lambda text: (_ for _ in ()).throw(vc.ClientError("no voice", "tts_error"))
    assert client.run() == 0 and any("could not speak" in l for l in lines)