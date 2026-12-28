"""WebSocket protocol tests (Starlette TestClient, fake n8n / STT / TTS)."""
import base64
import json

import pytest
from starlette.websockets import WebSocketDisconnect

from conftest import N8nError, N8nReply, read_until, types, wav_b64
from web_ui.ws import origin_allowed, split_sentences

PARIS = "Paris is the capital of France. It has about two million people."


def connect(client, **kwargs):
    ws = client.websocket_connect("/ws", **kwargs)
    return ws


def alive(ws):
    ws.send_json({"type": "ping"})
    assert ws.receive_json() == {"type": "pong"}


# ------------------------------------------------------------------ happy paths
def test_ready_event(client):
    with connect(client) as ws:
        ready = ws.receive_json()
        assert ready["type"] == "ready" and ready["chat_engine"] == "n8n" and ready["languages"] == ["en", "hi"]
        assert ready["auth_required"] is False


def test_text_turn_streams_reply_then_audio_sentence_by_sentence(client, fakes):
    with connect(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "text", "text": "capital of France?", "session_id": "s1"})
        events = read_until(ws, "done")
    assert types(events) == ["status", "reply", "status", "audio", "audio", "done"]
    assert events[0]["stage"] == "thinking" and events[2]["stage"] == "speaking"
    reply = events[1]
    assert reply["text"] == PARIS and reply["action"] == "none" and reply["session_id"] == "s1" and reply["new_session"] is True
    first, second = events[3], events[4]
    assert (first["index"], first["last"], second["index"], second["last"]) == (0, False, 1, True)
    assert base64.b64decode(first["data"]) == b"AUDIO[Paris is the capital of France.]"
    assert first["mime"] == "audio/mpeg"
    timings = events[5]["timings"]
    assert set(timings) == {"llm_ms", "first_audio_ms", "total_ms"} and timings["first_audio_ms"] <= timings["total_ms"]
    assert fakes.n8n.calls[0] == {"session_id": "s1", "message": "capital of France?", "history": []}


def test_audio_turn_transcribes_then_answers(client, fakes):
    fakes.stt.answer = "send a message to my team"
    fakes.n8n.script = [N8nReply("Done, I sent that to your team.", "send_message")]
    with connect(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "audio", "data": wav_b64(), "mime": "audio/wav", "language": "hi"})
        events = read_until(ws, "done")
    assert types(events)[:5] == ["status", "transcript", "status", "reply", "status"]
    assert events[0]["stage"] == "transcribing"
    assert events[1]["text"] == "send a message to my team" and events[1]["provider"] == "fake-stt" and events[1]["audio_seconds"] == 1.0
    assert events[3]["action"] == "send_message"
    assert fakes.stt.calls[0][1] == "hi" and fakes.n8n.calls[0]["message"] == "send a message to my team"
    assert {"stt_ms", "llm_ms", "first_audio_ms", "total_ms"} == set(events[-1]["timings"])


def test_memory_follows_the_session_id(client, fakes):
    with connect(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "text", "text": "first"})
        sid = read_until(ws, "done")[1]["session_id"]
        ws.send_json({"type": "text", "text": "second", "session_id": sid, "speak": False})
        read_until(ws, "done")
    assert fakes.n8n.calls[1]["history"] == [{"role": "user", "content": "first"}, {"role": "assistant", "content": PARIS}]


def test_speak_false_skips_the_voice(client, fakes):
    with connect(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "text", "text": "hi", "speak": False})
        events = read_until(ws, "done")
    assert types(events) == ["status", "reply", "done"] and fakes.tts.calls == []


def test_without_n8n_the_llm_answers_directly(make_client):
    client = make_client(with_n8n=False)
    with connect(client) as ws:
        assert ws.receive_json()["chat_engine"] == "direct"
        ws.send_json({"type": "text", "text": "hi", "speak": False})
        reply = read_until(ws, "done")[1]
    assert reply["text"] == "direct LLM reply" and reply["action"] == "none"


def test_reset_forgets_the_conversation(client):
    with connect(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "text", "text": "hi", "session_id": "abc", "speak": False})
        read_until(ws, "done")
        assert client.get("/sessions/abc").status_code == 200
        ws.send_json({"type": "reset", "session_id": "abc"})
        assert ws.receive_json() == {"type": "reset_done"}
    assert client.get("/sessions/abc").status_code == 404


# -------------------------------------------------------- the connection survives
@pytest.mark.parametrize("frame,code", [
    ("this is not json", "bad_message"),
    (json.dumps(["a", "list"]), "bad_message"),
    (json.dumps({"no": "type"}), "bad_message"),
    (json.dumps({"type": "dance"}), "bad_message"),
    (json.dumps({"type": "text", "text": "   "}), "bad_message"),
    (json.dumps({"type": "text", "text": "x" * 2001}), "bad_message"),
    (json.dumps({"type": "text", "text": "hi", "language": "fr"}), "bad_message"),
    (json.dumps({"type": "text", "text": "hi", "session_id": "bad id!"}), "bad_message"),
    (json.dumps({"type": "audio"}), "bad_message"),
    (json.dumps({"type": "audio", "data": "***not base64***"}), "bad_message"),
    (json.dumps({"type": "audio", "data": base64.b64encode(b"this is not audio").decode()}), "unsupported_audio"),
])
def test_bad_input_gives_an_error_event_and_keeps_the_connection(client, frame, code):
    with connect(client) as ws:
        ws.receive_json()
        ws.send_text(frame)
        error = read_until(ws, "error")[-1]          # (audio first announces "transcribing", then fails)
        assert error["code"] == code and error["request_id"] and error["message"]
        alive(ws)


def test_binary_frames_are_refused_politely(client):
    with connect(client) as ws:
        ws.receive_json()
        ws.send_bytes(b"\x00\x01")
        assert ws.receive_json()["code"] == "bad_message"
        alive(ws)


def test_oversized_recording(make_client):
    client = make_client(max_upload_mb=0.1)
    with connect(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "audio", "data": wav_b64(seconds=5)})            # about 160 KB
        assert ws.receive_json()["code"] == "upload_too_large"
        alive(ws)


def test_no_speech_then_a_normal_turn_works(client, fakes):
    import speech_recognition as sr
    fakes.stt.answer = sr.UnknownValueError()
    with connect(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "audio", "data": wav_b64()})
        events = read_until(ws, "error")
        assert types(events) == ["status", "error"] and events[1]["code"] == "no_speech_recognized"
        ws.send_json({"type": "text", "text": "hi", "speak": False})
        assert types(read_until(ws, "done")) == ["status", "reply", "done"]


def test_stt_failure_and_missing_stt_key(client, make_client, fakes, monkeypatch):
    from conftest import FakeSTT
    import stt
    fakes.stt.answer = stt.STTError("service down")
    with connect(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "audio", "data": wav_b64()})
        assert read_until(ws, "error")[-1]["code"] == "stt_error"
    monkeypatch.delenv("DEEPGRAM_API_KEY", raising=False)
    other = make_client(stt_provider="deepgram")
    with connect(other) as ws:
        ws.receive_json()
        ws.send_json({"type": "audio", "data": wav_b64()})
        error = read_until(ws, "error")[-1]
        assert error["code"] == "stt_not_configured" and "DEEPGRAM_API_KEY" in error["message"]


def test_n8n_failure_is_reported_and_not_remembered(client, fakes):
    fakes.n8n.script = [N8nError(502, "n8n_unreachable", "Cannot reach n8n")]
    with connect(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "text", "text": "hi", "session_id": "s", "speak": False})
        error = read_until(ws, "error")[-1]
        assert error["code"] == "n8n_unreachable"
        ws.send_json({"type": "text", "text": "hi again", "session_id": "s", "speak": False})
        read_until(ws, "done")
    assert fakes.n8n.calls[-1]["history"] == []


def test_voice_failure_keeps_the_text_reply_and_still_finishes(client, fakes):
    import tts
    fakes.tts.fail = tts.TTSError("no voice available")
    with connect(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "text", "text": "hi"})
        events = read_until(ws, "done")
    assert types(events) == ["status", "reply", "status", "error", "done"]
    assert events[3]["code"] == "tts_error" and events[1]["text"] == PARIS


def test_missing_tts_key_is_reported_after_the_reply(make_client, monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    client = make_client(tts=False, tts_provider="elevenlabs")
    with connect(client) as ws:
        ws.receive_json()
        ws.send_json({"type": "text", "text": "hi"})
        events = read_until(ws, "done")
    assert types(events) == ["status", "reply", "error", "done"] and events[2]["code"] == "tts_not_configured"


# ------------------------------------------------------------------------ security
def test_access_key_is_required_as_the_first_message(make_client):
    client = make_client(access_key="s3cret")
    with connect(client) as ws:
        ws.send_json({"type": "auth", "api_key": "s3cret"})
        assert ws.receive_json()["type"] == "ready"
        alive(ws)
    for first in ({"type": "auth", "api_key": "wrong"}, {"type": "ping"}, {"type": "auth"}):
        with connect(client) as ws:
            ws.send_json(first)
            assert ws.receive_json()["code"] == "unauthorized"
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 4401


def test_other_websites_cannot_use_the_socket(make_client):
    client = make_client(cors_origins=("*", "http://localhost:5173"))
    with pytest.raises(WebSocketDisconnect):
        with connect(client, headers={"origin": "http://evil.example"}):
            pass
    with connect(client, headers={"origin": "http://testserver"}) as ws:             # same host as the server
        assert ws.receive_json()["type"] == "ready"
    with connect(client, headers={"origin": "http://localhost:5173"}) as ws:         # explicitly allowed
        assert ws.receive_json()["type"] == "ready"
    with connect(client) as ws:                                                      # no Origin header: curl, scripts
        assert ws.receive_json()["type"] == "ready"


def test_origin_allowed_rules():
    assert origin_allowed(None, "localhost:8000", ())
    assert origin_allowed("http://localhost:8000", "localhost:8000", ())
    assert origin_allowed("http://127.0.0.1:8000", "127.0.0.1:8000", ())
    assert not origin_allowed("http://localhost:3000", "localhost:8000", ())
    assert not origin_allowed("http://evil.example", "localhost:8000", ())
    assert origin_allowed("http://localhost:3000", "localhost:8000", ("http://localhost:3000",))


# ------------------------------------------------------------------------- helpers
@pytest.mark.parametrize("text,expected", [
    ("Paris is the capital of France. It has about two million people.",
     ["Paris is the capital of France.", "It has about two million people."]),
    ("Sure. I can do that for you.", ["Sure. I can do that for you."]),                 # tiny first piece merges
    ("One sentence only", ["One sentence only"]),
    ("It is sunny today in Mumbai! Do you need an umbrella? No, you will not.",
     ["It is sunny today in Mumbai!", "Do you need an umbrella? No, you will not."]),     # 24 chars is "short": merged
    ("नमस्ते! मैं आपकी मदद कर सकता हूँ। आप क्या जानना चाहते हैं?", ["नमस्ते! मैं आपकी मदद कर सकता हूँ। आप क्या जानना चाहते हैं?"]),
    ("", []), ("   ", []),
])
def test_split_sentences(text, expected):
    assert split_sentences(text) == expected


def test_split_sentences_limits_the_number_of_chunks():
    text = " ".join(f"This is the sentence number {n}." for n in range(1, 12))
    chunks = split_sentences(text, max_chunks=4)
    assert len(chunks) == 4 and " ".join(chunks) == text