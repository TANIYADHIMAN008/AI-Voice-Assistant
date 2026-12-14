"""Run with: pytest -q   (no audio device or internet needed)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tts  # noqa: E402


@pytest.mark.parametrize("text,expected", [
    ("Hello world", "en"),
    ("नमस्ते दुनिया", "hi"),
    ("Hello नमस्ते", "hi"),      # mixed text -> Hindi voice
    ("123 !?", "en"),
])
def test_detect_language(text, expected):
    assert tts.detect_language(text) == expected


def test_empty_text_rejected():
    with pytest.raises(tts.TTSError):
        tts.speak("   ")


def test_unsupported_language_rejected():
    with pytest.raises(tts.TTSError):
        tts.speak("hola", lang="es")
