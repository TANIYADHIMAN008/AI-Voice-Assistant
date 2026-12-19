
"""Wiring tests for the Step 6 voice agent."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import better_agent  # noqa: E402
import providers  # noqa: E402
from providers import sr  # noqa: E402


class RecordingTTS(providers.TTSProvider):
    name = label = "rec"

    def __init__(self, events):
        self.events = events

    def synthesize(self, text, lang):
        self.events.append(("synthesize", text, lang))
        return b"AUDIO", "mp3"


def test_speaker_synthesizes_then_signals_start_then_plays():
    events = []

    speak = better_agent.make_provider_speaker(
        RecordingTTS(events),
        play=lambda audio, ext: events.append(("play", audio, ext)),
    )

    speak("hello", lambda: events.append(("on_start",)))

    assert events == [
        ("synthesize", "hello", "en"),
        ("on_start",),
        ("play", b"AUDIO", "mp3"),
    ]


def test_speaker_picks_hindi_for_devanagari():
    events = []

    better_agent.make_provider_speaker(
        RecordingTTS(events),
        play=lambda audio, ext: None,
    )("नमस्ते", lambda: None)

    assert events[0][2] == "hi"


def test_muted_speaker_only_signals_start():
    events = []

    speak = better_agent.make_provider_speaker(None)
    speak("hello", lambda: events.append("started"))

    assert events == ["started"]


def test_listener_records_then_uses_chosen_stt_and_timestamps(monkeypatch):
    class FakeMic:
        def __enter__(self):
            return "source"

        def __exit__(self, *args):
            return False

    class FakeRecognizer:
        pause_threshold = 0.8

        def listen(self, source, timeout, phrase_time_limit):
            return "AUDIO"

    class FakeSTT(providers.STTProvider):
        label = "fake"

        def transcribe(self, audio, language):
            assert (audio, language) == ("AUDIO", "hi")
            return "नमस्ते"

    heard = better_agent.make_provider_listener(
        FakeMic(),
        FakeRecognizer(),
        FakeSTT(),
        "hi",
        10,
        15,
    )()

    assert heard.text == "नमस्ते"
    assert heard.endpoint_s == 0.8
    assert heard.stt_done >= heard.speech_end > 0


def test_stt_errors_reach_the_agent_loop_unchanged():
    class FailingSTT(providers.STTProvider):
        label = "fail"

        def transcribe(self, audio, language):
            raise sr.UnknownValueError()

    class FakeMic:
        def __enter__(self):
            return "s"

        def __exit__(self, *args):
            return False

    class FakeRecognizer:
        pause_threshold = 0.8

        def listen(self, *args, **kwargs):
            return "AUDIO"

    with pytest.raises(sr.UnknownValueError):
        better_agent.make_provider_listener(
            FakeMic(),
            FakeRecognizer(),
            FailingSTT(),
            "en",
            1,
            1,
        )()


def clean_env(monkeypatch):
    """Remove API keys and prevent the real .env from affecting tests."""
    for var in (
        "GEMINI_API_KEY",
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "DEEPGRAM_API_KEY",
        "ELEVENLABS_API_KEY",
        "LLM_PROVIDER",
    ):
        monkeypatch.delenv(var, raising=False)

    monkeypatch.setattr(
        better_agent.providers,
        "load_env",
        lambda: None,
    )


def test_missing_llm_key_stops_early(monkeypatch, capsys):
    clean_env(monkeypatch)

    assert better_agent.main(["--text", "--mute"]) == 1

    error = capsys.readouterr().err
    assert "GEMINI_API_KEY is missing" in error


def test_missing_stt_key_stops_before_the_microphone_opens(
    monkeypatch,
    capsys,
):
    clean_env(monkeypatch)

    # Provide a dummy Gemini key so the test reaches Deepgram validation.
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")

    assert better_agent.main(
        ["--stt", "deepgram", "--mute"]
    ) == 1

    error = capsys.readouterr().err
    assert "DEEPGRAM_API_KEY is missing" in error


def test_missing_tts_key_stops_early(monkeypatch, capsys):
    clean_env(monkeypatch)

    # Provide a dummy Gemini key so the test reaches ElevenLabs validation.
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")

    assert better_agent.main(
        ["--text", "--tts", "elevenlabs"]
    ) == 1

    error = capsys.readouterr().err
    assert "ELEVENLABS_API_KEY is missing" in error
