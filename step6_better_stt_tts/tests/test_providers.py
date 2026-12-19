"""Provider tests: the network is replaced by a fake `requests.request`."""
import sys
from array import array
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import providers  # noqa: E402
from providers import sr, stt, tts  # noqa: E402


class FakeResponse:
    def __init__(self, status=200, json_data=None, content=b"", text=""):
        self.status_code, self._json, self.content, self.text = status, json_data, content, text

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


@pytest.fixture
def http(monkeypatch):
    """Records the request and returns whatever response the test sets."""
    box = {"response": FakeResponse(), "calls": []}

    def fake_request(method, url, timeout=None, **kwargs):
        box["calls"].append({"method": method, "url": url, **kwargs})
        if isinstance(box["response"], Exception):
            raise box["response"]
        return box["response"]

    monkeypatch.setattr(providers.requests, "request", fake_request)
    return box


def make_audio():
    return sr.AudioData(array("h", [0, 100, -100] * 1000).tobytes(), 16000, 2)


# ----------------------------------------------------------------------- STT
def test_openai_stt_request_and_result(http):
    http["response"] = FakeResponse(json_data={"text": "  hello world "})
    provider = providers.OpenAISTT("KEY", "gpt-transcribe")
    assert provider.transcribe(make_audio(), "en-IN") == "hello world"
    call = http["calls"][0]
    assert call["url"] == providers.OPENAI_STT_URL and call["headers"]["Authorization"] == "Bearer KEY"
    assert call["data"] == {"model": "gpt-transcribe", "language": "en"}      # 'en-IN' -> 'en'
    name, wav, mime = call["files"]["file"]
    assert wav[:4] == b"RIFF" and mime == "audio/wav"


def test_deepgram_stt_request_and_result(http):
    http["response"] = FakeResponse(json_data={"results": {"channels": [{"alternatives": [
        {"transcript": "नमस्ते दुनिया", "confidence": 0.9}]}]}})
    provider = providers.DeepgramSTT("KEY", "nova-3")
    assert provider.transcribe(make_audio(), "hi") == "नमस्ते दुनिया"
    call = http["calls"][0]
    assert call["headers"]["Authorization"] == "Token KEY"
    assert call["params"]["language"] == "hi" and call["params"]["model"] == "nova-3"
    assert call["data"][:4] == b"RIFF"


@pytest.mark.parametrize("provider,reply", [
    (providers.OpenAISTT("k"), {"text": "   "}),
    (providers.DeepgramSTT("k"), {"results": {"channels": [{"alternatives": [{"transcript": ""}]}]}}),
])
def test_empty_transcript_means_nothing_recognised(http, provider, reply):
    http["response"] = FakeResponse(json_data=reply)
    with pytest.raises(sr.UnknownValueError):
        provider.transcribe(make_audio(), "en")


@pytest.mark.parametrize("response,words", [
    (FakeResponse(status=401), "key was rejected"),
    (FakeResponse(status=429), "rate limit"),
    (FakeResponse(status=500, text="server broke"), "HTTP 500"),
    (FakeResponse(status=200, json_data=None), "not valid JSON"),
    (requests.ConnectionError("down"), "cannot reach"),
])
def test_stt_service_problems_become_stt_errors(http, response, words):
    http["response"] = response
    with pytest.raises(stt.STTError) as err:
        providers.OpenAISTT("k").transcribe(make_audio(), "en")
    assert words in str(err.value)


def test_deepgram_unexpected_reply_is_clean_error(http):
    http["response"] = FakeResponse(json_data={"oops": 1})
    with pytest.raises(stt.STTError):
        providers.DeepgramSTT("k").transcribe(make_audio(), "en")


def test_google_provider_uses_step2_recogniser(monkeypatch):
    seen = {}

    def fake_transcribe(recognizer, audio, language):
        seen["language"] = language
        return stt.Transcript("hi there", None)

    monkeypatch.setattr(providers.stt, "transcribe", fake_transcribe)
    assert providers.GoogleSTT().transcribe(make_audio(), "hi") == "hi there"
    assert seen["language"] == "hi-IN"


# ----------------------------------------------------------------------- TTS
def test_elevenlabs_request_and_result(http):
    http["response"] = FakeResponse(content=b"MP3DATA")
    provider = providers.ElevenLabsTTS("KEY", "VOICE1", "eleven_flash_v2_5")
    assert provider.synthesize("hello", "en") == (b"MP3DATA", "mp3")
    call = http["calls"][0]
    assert call["url"].endswith("/v1/text-to-speech/VOICE1") and call["headers"]["xi-api-key"] == "KEY"
    assert call["json"] == {"text": "hello", "model_id": "eleven_flash_v2_5"}


def test_elevenlabs_errors(http):
    http["response"] = FakeResponse(status=401)
    with pytest.raises(tts.TTSError):
        providers.ElevenLabsTTS("k").synthesize("x", "en")
    http["response"] = FakeResponse(content=b"")
    with pytest.raises(tts.TTSError):
        providers.ElevenLabsTTS("k").synthesize("x", "en")


def test_local_tts_wraps_a_step1_engine(monkeypatch):
    provider = providers.LocalTTS("gtts")
    monkeypatch.setattr(provider._engine, "save", lambda text, lang, path: path.write_bytes(b"FAKE-MP3"))
    assert provider.synthesize("hi", "en") == (b"FAKE-MP3", "mp3")


def test_play_bytes_plays_a_real_file(monkeypatch):
    played = []
    monkeypatch.setattr(providers.tts, "play_audio_file", lambda p: played.append((p.suffix, p.read_bytes())))
    providers.play_bytes(b"AUDIO", "mp3")
    assert played == [(".mp3", b"AUDIO")]


# ------------------------------------------------------- factories and prices
def test_prices_come_from_the_model():
    assert providers.OpenAISTT("k", "gpt-transcribe").price_per_min == 0.0045
    assert providers.OpenAISTT("k", "whisper-1").price_per_min == 0.006
    assert providers.DeepgramSTT("k").price_per_min == 0.0043
    assert providers.ElevenLabsTTS("k", model="eleven_flash_v2_5").price_per_1k_chars == 0.04
    assert providers.ElevenLabsTTS("k", model="eleven_multilingual_v2").price_per_1k_chars == 0.08
    assert providers.GoogleSTT().price_per_min == 0 and providers.LocalTTS("gtts").price_per_1k_chars == 0


def test_factories_need_keys_and_say_which():
    with pytest.raises(stt.STTError) as err:
        providers.make_stt("openai", {})
    assert "OPENAI_API_KEY" in str(err.value)
    with pytest.raises(stt.STTError):
        providers.make_stt("deepgram", {})
    with pytest.raises(tts.TTSError) as err:
        providers.make_tts("elevenlabs", {})
    assert "ELEVENLABS_API_KEY" in str(err.value)
    with pytest.raises(stt.STTError):
        providers.make_stt("whatever", {})


def test_factories_read_models_and_voice_from_env():
    s = providers.make_stt("openai", {"OPENAI_API_KEY": "k", "OPENAI_STT_MODEL": "whisper-1"})
    assert s.model == "whisper-1"
    t = providers.make_tts("elevenlabs", {"ELEVENLABS_API_KEY": "k", "ELEVENLABS_VOICE_ID": "V",
                                          "ELEVENLABS_MODEL": "eleven_multilingual_v2"})
    assert (t.voice_id, t.model) == ("V", "eleven_multilingual_v2")


def test_auto_picks_the_best_service_you_have_a_key_for():
    assert providers.default_stt_name({}) == "google"
    assert providers.default_stt_name({"DEEPGRAM_API_KEY": "k"}) == "deepgram"
    assert providers.default_stt_name({"DEEPGRAM_API_KEY": "k", "OPENAI_API_KEY": "k"}) == "openai"
    assert providers.default_tts_name({}) == "gtts"
    assert providers.default_tts_name({"ELEVENLABS_API_KEY": "k"}) == "elevenlabs"
    assert providers.available_stt({"OPENAI_API_KEY": "k"}) == ["google", "openai"]
    assert providers.available_tts({}) == ["pyttsx3", "gtts"]


def test_no_keys_in_source_files():
    for name in ("providers.py", "benchmark.py", "better_agent.py"):
        text = (Path(__file__).resolve().parents[1] / name).read_text(encoding="utf-8")
        assert "sk-" not in text and "xi-api-key\": \"" not in text