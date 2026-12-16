"""Run with: pytest -q   (no microphone, speaker or internet needed)."""
import sys
from pathlib import Path

import pytest
import speech_recognition as sr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import echo_bot  # noqa: E402
from echo_bot import EchoBot, is_exit_command, stt, tts  # noqa: E402


@pytest.mark.parametrize("text,expected", [
    ("exit", True), ("Exit.", True), ("QUIT", True), ("please exit now", True),
    ("एक्ज़िट", True), ("एग्जिट", True), ("बंद करो", True),
    ("hello", False), ("", False),
    ("I want to exit the building", False),   # long sentence must not quit the bot
    ("exiting", False),
])
def test_is_exit_command(text, expected):
    assert is_exit_command(text) is expected


def make_bot(events, **kwargs):
    """Bot whose 'microphone' yields `events` (str, or exception to raise)."""
    queue = list(events)
    spoken = []

    def listen():
        item = queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    return EchoBot(listen, spoken.append, **kwargs), spoken


def test_echoes_then_exits():
    bot, spoken = make_bot(["hello there", "how are you", "exit"])
    assert bot.run() == 0
    assert spoken[1:3] == ["hello there", "how are you"]       # [0] is the greeting
    assert spoken[-1] == "Goodbye!"
    assert "exit" not in spoken[1:-1]                          # exit word is not echoed


def test_prefix():
    bot, spoken = make_bot(["hello", "exit"], prefix="You said")
    bot.run()
    assert "You said hello" in spoken


def test_hindi_messages():
    bot, spoken = make_bot(["नमस्ते", "एक्ज़िट"], lang="hi")
    assert bot.run() == 0
    assert spoken[-1] == "अलविदा!"


def test_silence_is_ignored_and_unclear_speech_gets_apology():
    bot, spoken = make_bot([sr.WaitTimeoutError(), sr.UnknownValueError(), "exit"])
    assert bot.run() == 0
    assert "Sorry, I did not catch that." in spoken


def test_gives_up_after_consecutive_service_errors():
    bot, _ = make_bot([stt.STTError("offline")] * 3, max_errors=3)
    assert bot.run() == 1


def test_error_counter_resets_after_good_turn():
    events = [stt.STTError("x"), stt.STTError("x"), "hello", stt.STTError("x"), stt.STTError("x"), "exit"]
    bot, _ = make_bot(events, max_errors=3)
    assert bot.run() == 0


def test_tts_failure_does_not_stop_the_loop():
    queue = ["hello", "exit"]

    def speak(text):
        raise tts.TTSError("no audio device")

    bot = EchoBot(lambda: queue.pop(0), speak)
    assert bot.run() == 0


def test_missing_microphone_is_clean_error(monkeypatch):
    def boom(*a, **k):
        raise AttributeError("Could not find PyAudio")
    monkeypatch.setattr(echo_bot.sr, "Microphone", boom)
    with pytest.raises(stt.STTError):
        echo_bot.open_microphone(None)
    assert echo_bot.main([]) == 1