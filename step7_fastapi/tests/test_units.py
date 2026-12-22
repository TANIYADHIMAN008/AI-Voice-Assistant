"""Unit tests for settings, sessions and audio decoding."""
import pytest

from conftest import wav_bytes
from voice_api.audio import UnsupportedAudio, audio_seconds, decode_audio, is_wav
from voice_api.config import ConfigError, Settings
from voice_api.services import SessionStore


def test_settings_defaults_and_env():
    s = Settings.from_env({})
    assert (s.stt_provider, s.history_messages, s.max_upload_mb, s.cors_origins, s.access_key) == ("auto", 10, 10.0, ("*",), None)
    s = Settings.from_env({"STT_PROVIDER": "Deepgram", "HISTORY_MESSAGES": "20", "MAX_UPLOAD_MB": "2.5",
                           "CORS_ORIGINS": "http://a.com, http://b.com", "API_ACCESS_KEY": " k ",
                           "LOG_FORMAT": "JSON", "LLM_PROVIDER": "OpenAI"})
    assert s.stt_provider == "deepgram" and s.history_messages == 20 and s.max_upload_mb == 2.5
    assert s.cors_origins == ("http://a.com", "http://b.com") and s.access_key == "k"
    assert s.log_format == "json" and s.llm_provider == "openai"


@pytest.mark.parametrize("env,word", [
    ({"STT_PROVIDER": "siri"}, "STT_PROVIDER"), ({"TTS_PROVIDER": "x"}, "TTS_PROVIDER"),
    ({"MAX_TOKENS": "abc"}, "MAX_TOKENS"), ({"MAX_SESSIONS": "0"}, "MAX_SESSIONS"),
    ({"LOG_FORMAT": "xml"}, "LOG_FORMAT"),
])
def test_invalid_settings_are_explained(env, word):
    with pytest.raises(ConfigError) as err:
        Settings.from_env(env)
    assert word in str(err.value)


def test_session_store_expiry_and_eviction():
    now = [0.0]
    store = SessionStore(ttl_seconds=100, max_sessions=2, clock=lambda: now[0])
    a, created = store.get_or_create("a", 10)
    assert created and not store.get_or_create("a", 10)[1]
    store.get_or_create("b", 10)
    store.get_or_create("c", 10)                       # store is full: the least recently used ("a") goes
    assert store.get("a") is None and store.get("b") and store.get("c")
    now[0] = 101                                       # everything idle for > ttl expires
    assert len(store) == 0 and store.get("b") is None


def test_session_store_generates_ids_and_deletes():
    store = SessionStore(100, 10)
    session, created = store.get_or_create(None, 4)
    assert created and len(session.id) == 16
    assert store.delete(session.id) is True and store.delete(session.id) is False


def test_decode_wav_and_errors():
    audio = decode_audio(wav_bytes(1.5))
    assert audio_seconds(audio) == pytest.approx(1.5) and is_wav(wav_bytes())
    with pytest.raises(UnsupportedAudio):
        decode_audio(b"definitely not audio")
    with pytest.raises(UnsupportedAudio):
        decode_audio(b"RIFF\x00\x00\x00\x00WAVEjunk")          # looks like WAV, is not