"""Conversation-loop tests with a fake microphone and speaker."""
import random
import sys
from datetime import datetime
from pathlib import Path

import speech_recognition as sr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import intents  # noqa: E402
import weather  # noqa: E402
from voice_agent import VoiceAgent, stt, tts  # noqa: E402


def make_bot(events, **kwargs):
    queue, spoken = list(events), []

    def listen():
        item = queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    ctx = intents.Context(now=lambda: datetime(2026, 12, 16, 15, 5), rng=random.Random(0),
                          weather_fn=lambda city: weather.WeatherReport(city, 20, 0))
    return VoiceAgent(listen, spoken.append, intents.RuleBasedAgent(ctx), **kwargs), spoken


def test_answers_commands_then_exits():
    bot, spoken = make_bot(["what time is it", "what is 5 plus 3", "exit"])
    assert bot.run() == 0
    assert spoken[1:3] == ["It is 3:05 PM.", "5 plus 3 is 8."]   # [0] is the greeting
    assert spoken[-1] == "Goodbye!"


def test_unknown_command_gets_fallback():
    bot, spoken = make_bot(["blah", "exit"])
    bot.run()
    assert "Say help" in spoken[1]


def test_hindi_session():
    bot, spoken = make_bot(["समय क्या हुआ है", "एक्ज़िट"], lang="hi")
    assert bot.run() == 0
    assert spoken[1].startswith("अभी दोपहर")
    assert spoken[-1] == "अलविदा!"


def test_silence_unclear_speech_and_service_errors():
    bot, spoken = make_bot([sr.WaitTimeoutError(), sr.UnknownValueError(), "exit"])
    assert bot.run() == 0
    assert "Sorry, I did not catch that." in spoken

    bot, _ = make_bot([stt.STTError("offline")] * 2, max_errors=2)
    assert bot.run() == 1


def test_tts_failure_does_not_stop_the_loop():
    queue = ["hello", "exit"]

    def speak(text):
        raise tts.TTSError("no audio device")

    ctx = intents.Context()
    bot = VoiceAgent(lambda: queue.pop(0), speak, intents.RuleBasedAgent(ctx))
    assert bot.run() == 0


def test_typed_mode_ends_cleanly_at_eof():
    bot, _ = make_bot(["hello", EOFError()], text_mode=True)
    assert bot.run() == 0