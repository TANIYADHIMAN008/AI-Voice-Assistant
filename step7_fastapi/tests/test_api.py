
"""Endpoint tests. Run with: pytest -q (no API keys, no internet, no microphone)."""

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest
import requests
import speech_recognition as sr

import llm
import stt
import tts
from conftest import wav_bytes


def error_of(response):
    body = response.json()["error"]
    assert set(body) == {"code", "message", "request_id"}
    assert response.headers["X-Request-ID"] == body["request_id"]
    return body["code"]


# ------------------------------------------------------------------- /health
def test_health_is_open_and_reports_providers(client):
    data = client.get("/health").json()
    assert data["status"] == "ok" and data["active_sessions"] == 0
    assert data["llm"]["configured"] is True and data["stt"]["configured"] is True


def test_health_works_without_any_keys(monkeypatch):
    """The API (and its /docs page) must start even when keys are missing."""
    from fastapi.testclient import TestClient
    from voice_api.config import Settings
    from voice_api.main import create_app

    for var in (
        "GEMINI_API_KEY",
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "DEEPGRAM_API_KEY",
        "ELEVENLABS_API_KEY",
        "LLM_PROVIDER",
    ):
        monkeypatch.delenv(var, raising=False)

    client = TestClient(create_app(Settings(), load_env=False))
    data = client.get("/health").json()

    assert data["llm"]["configured"] is False
    assert "GEMINI_API_KEY" in data["llm"]["detail"]
    assert client.get("/docs").status_code == 200

    response = client.post("/chat", json={"message": "hi"})
    assert response.status_code == 503
    assert error_of(response) == "llm_not_configured"


# ---------------------------------------------------------------------- /chat
def test_chat_starts_a_session_and_remembers_it(client, fakes):
    first = client.post(
        "/chat",
        json={"message": "What is the capital of France?"},
    )
    assert first.status_code == 200

    body = first.json()
    assert body["reply"] == "reply 1" and body["new_session"] is True
    assert body["messages_in_memory"] == 2
    assert body["model"] == "fake-model" and body["llm_ms"] >= 0

    second = client.post(
        "/chat",
        json={
            "message": "And its population?",
            "session_id": body["session_id"],
        },
    ).json()

    assert second["new_session"] is False
    assert second["messages_in_memory"] == 4

    sent = fakes.llm.calls[1][0]
    assert [m["content"] for m in sent] == [
        "What is the capital of France?",
        "reply 1",
        "And its population?",
    ]
    assert "voice assistant" in fakes.llm.calls[0][1]


def test_sessions_are_separate(client, fakes):
    client.post("/chat", json={"message": "a", "session_id": "one"})
    client.post("/chat", json={"message": "b", "session_id": "two"})

    assert [m["content"] for m in fakes.llm.calls[1][0]] == ["b"]


def test_memory_window_is_limited(make_client, fakes):
    client, _ = make_client(history_messages=4)

    for i in range(1, 5):
        client.post("/chat", json={"message": f"q{i}", "session_id": "s"})

    assert [m["content"] for m in fakes.llm.calls[-1][0]] == [
        "q2",
        "reply 2",
        "q3",
        "reply 3",
        "q4",
    ]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"message": ""},
        {"message": "   "},
        {"message": "x" * 2001},
        {"message": "hi", "session_id": "has spaces"},
        {"message": "hi", "session_id": "x" * 65},
    ],
)
def test_chat_validation_errors_use_the_standard_shape(client, payload):
    response = client.post("/chat", json=payload)
    assert response.status_code == 422
    assert error_of(response) == "validation_error"


def test_llm_failures_map_to_clear_statuses(client, fakes):
    fakes.llm.errors = [
        llm.LLMError("rate limit"),
        llm.LLMError("bad key", fatal=True),
    ]

    temporary = client.post("/chat", json={"message": "hi", "session_id": "s"})
    assert temporary.status_code == 502
    assert error_of(temporary) == "llm_error"

    permanent = client.post("/chat", json={"message": "hi", "session_id": "s"})
    assert permanent.status_code == 503
    assert error_of(permanent) == "llm_unavailable"

    # Failed turns leave nothing in memory, and the session still works afterwards.
    ok = client.post("/chat", json={"message": "hi", "session_id": "s"}).json()
    assert ok["messages_in_memory"] == 2


def test_unexpected_exception_returns_generic_500(client, fakes):
    fakes.llm.errors = [RuntimeError("secret internal detail")]

    response = client.post("/chat", json={"message": "hi"})
    assert response.status_code == 500
    assert error_of(response) == "internal_error"
    assert "secret" not in response.text


# ----------------------------------------------------------------- /transcribe
def upload(client, data, name="speech.wav", **form):
    return client.post(
        "/transcribe",
        files={"file": (name, data, "audio/wav")},
        data=form,
    )


def test_transcribe_wav(client, fakes):
    response = upload(client, wav_bytes(2.0), language="hi")
    assert response.status_code == 200

    body = response.json()
    assert body["text"] == "hello world"
    assert body["language"] == "hi"
    assert body["provider"] == "fake-stt"
    assert body["audio_seconds"] == 2.0
    assert body["estimated_cost_usd"] == pytest.approx(0.0002)

    audio, language = fakes.stt.calls[0]
    assert language == "hi"
    assert audio.sample_rate == 16000


def test_transcribe_errors(client, fakes):
    fakes.stt.answer = sr.UnknownValueError()

    response = upload(client, wav_bytes())
    assert response.status_code == 422
    assert error_of(response) == "no_speech_recognized"

    fakes.stt.answer = stt.STTError("service down")

    response = upload(client, wav_bytes())
    assert response.status_code == 502
    assert error_of(response) == "stt_error"


def test_transcribe_rejects_bad_uploads(client, make_client):
    assert error_of(upload(client, b"")) == "empty_upload"

    garbage = upload(client, b"this is not audio")
    assert garbage.status_code == 415
    assert error_of(garbage) == "unsupported_audio"

    assert upload(client, wav_bytes(), language="fr").status_code == 422
    assert client.post("/transcribe").status_code == 422

    small_client, _ = make_client(max_upload_mb=0.1)
    too_big = upload(small_client, wav_bytes(5.0))
    assert too_big.status_code == 413
    assert error_of(too_big) == "upload_too_large"


def test_transcribe_provider_not_configured_is_503(client, monkeypatch):
    monkeypatch.delenv("DEEPGRAM_API_KEY", raising=False)

    response = upload(client, wav_bytes(), provider="deepgram")
    assert response.status_code == 503
    assert error_of(response) == "stt_not_configured"
    assert "DEEPGRAM_API_KEY" in response.json()["error"]["message"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
@pytest.mark.parametrize(
    "fmt,args",
    [
        ("webm", ["-c:a", "libopus"]),
        ("mp3", []),
    ],
)
def test_transcribe_browser_formats_via_ffmpeg(client, fakes, fmt, args):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"clip.{fmt}"

        subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=1",
                *args,
                str(path),
            ],
            check=True,
        )

        response = upload(client, path.read_bytes(), name=f"clip.{fmt}")

    assert response.status_code == 200
    assert fakes.stt.calls[0][0].sample_rate == 16000


# ---------------------------------------------------------------------- /speak
def test_speak_returns_audio(client, fakes):
    response = client.post("/speak", json={"text": "Hello there"})

    assert response.status_code == 200
    assert response.content == b"MP3-BYTES"
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.headers["X-TTS-Provider"] == "fake-tts"

    client.post("/speak", json={"text": "नमस्ते"})
    assert [lang for _, lang in fakes.tts.calls] == ["en", "hi"]


def test_speak_errors(client, fakes):
    assert client.post("/speak", json={"text": " "}).status_code == 422

    fakes.tts.synthesize = lambda text, lang: (
        _ for _ in ()
    ).throw(tts.TTSError("no voice"))

    response = client.post("/speak", json={"text": "hi"})
    assert response.status_code == 502
    assert error_of(response) == "tts_error"


# -------------------------------------------------------------------- /sessions
def test_session_history_and_delete(client):
    client.post("/chat", json={"message": "hello", "session_id": "abc"})

    history = client.get("/sessions/abc").json()
    assert history == {
        "session_id": "abc",
        "messages": [
            {"role": "user", "content": "hello"},
            {"role": "assistant", "content": "reply 1"},
        ],
    }

    assert client.delete("/sessions/abc").status_code == 204

    missing = client.get("/sessions/abc")
    assert missing.status_code == 404
    assert error_of(missing) == "session_not_found"
    assert client.delete("/sessions/abc").status_code == 404


# --------------------------------------------------------------- access key
def test_access_key_protects_everything_except_health(make_client):
    client, _ = make_client(access_key="s3cret")

    assert client.get("/health").status_code == 200

    denied = client.post("/chat", json={"message": "hi"})
    assert denied.status_code == 401
    assert error_of(denied) == "unauthorized"

    wrong_key = client.post(
        "/chat",
        json={"message": "hi"},
        headers={"X-API-Key": "wrong"},
    )
    assert wrong_key.status_code == 401

    valid_key = client.post(
        "/chat",
        json={"message": "hi"},
        headers={"X-API-Key": "s3cret"},
    )
    assert valid_key.status_code == 200

    assert client.get("/sessions/x").status_code == 401


# ------------------------------------------------------------ logging / headers
def test_request_id_header_and_logging_without_message_text(client, caplog):
    with caplog.at_level(logging.INFO, logger="voice_api"):
        response = client.post(
            "/chat",
            json={"message": "my private question"},
            headers={"X-Request-ID": "trace-1"},
        )

    assert response.headers["X-Request-ID"] == "trace-1"

    log_text = "\n".join(r.getMessage() for r in caplog.records)
    assert "POST /chat -> 200" in log_text
    assert "in_chars=19" in log_text
    assert "my private question" not in log_text


def test_unknown_route_and_method_use_the_standard_shape(client):
    assert error_of(client.get("/nope")) == "not_found"
    assert error_of(client.get("/chat")) == "method_not_allowed"


def test_cors_allows_browser_calls(client):
    response = client.options(
        "/chat",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert response.status_code == 200
    assert "access-control-allow-origin" in response.headers


def test_openapi_documents_every_endpoint(client):
    schema = client.get("/openapi.json").json()

    assert set(schema["paths"]) == {
        "/health",
        "/chat",
        "/transcribe",
        "/speak",
        "/sessions/{session_id}",
    }
    assert "502" in schema["paths"]["/chat"]["post"]["responses"]
