"""Run with: pytest -q   (no microphone, PyAudio or internet needed)."""
import csv
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import speech_recognition as sr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import stt  # noqa: E402


def make_audio(samples: list[int], rate: int = 16000) -> sr.AudioData:
    from array import array
    return sr.AudioData(array("h", samples).tobytes(), rate, 2)


@pytest.mark.parametrize("name,code", [("en", "en-IN"), ("HI", "hi-IN"), ("en-US", "en-US")])
def test_resolve_language(name, code):
    assert stt.resolve_language(name) == code


def test_parse_success_with_confidence():
    resp = {"alternative": [{"transcript": " hello world ", "confidence": 0.93}], "final": True}
    result = stt.parse_google_response(resp)
    assert result.text == "hello world" and result.confidence == 0.93


def test_parse_success_without_confidence():
    result = stt.parse_google_response({"alternative": [{"transcript": "नमस्ते"}]})
    assert result.text == "नमस्ते" and result.confidence is None


@pytest.mark.parametrize("bad", [[], {}, {"alternative": []}, {"alternative": [{"transcript": " "}]}])
def test_parse_nothing_understood(bad):
    with pytest.raises(sr.UnknownValueError):
        stt.parse_google_response(bad)


def test_rms_silence_vs_loud():
    assert stt.rms_level(make_audio([0] * 100)) == 0
    assert stt.rms_level(make_audio([1000, -1000] * 50)) == pytest.approx(1000)


def test_clip_seconds():
    assert stt.clip_seconds(make_audio([0] * 16000)) == pytest.approx(1.0)


def test_transcribe_passes_language_and_parses():
    rec = MagicMock()
    rec.recognize_google.return_value = {"alternative": [{"transcript": "hi", "confidence": 0.8}]}
    out = stt.transcribe(rec, make_audio([0] * 10), "hi-IN")
    rec.recognize_google.assert_called_once()
    assert rec.recognize_google.call_args.kwargs["language"] == "hi-IN"
    assert out.text == "hi"


def test_transcribe_network_error_becomes_stterror():
    rec = MagicMock()
    rec.recognize_google.side_effect = sr.RequestError("no internet")
    with pytest.raises(stt.STTError):
        stt.transcribe(rec, make_audio([0] * 10), "en-IN")


def test_append_csv_writes_header_once(tmp_path):
    path = tmp_path / "log.csv"
    stt.append_csv(path, {"a": 1, "b": "x"})
    stt.append_csv(path, {"a": 2, "b": "y"})
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    assert [r["a"] for r in rows] == ["1", "2"]


def test_missing_file_is_clean_error(tmp_path):
    args = stt.build_parser().parse_args(["--file", str(tmp_path / "nope.wav")])
    with pytest.raises(stt.STTError):
        stt.run_file(args, stt.make_recognizer(None, 0.8))


def test_no_microphone_is_clean_error(monkeypatch):
    def boom(*a, **k):
        raise AttributeError("Could not find PyAudio")
    monkeypatch.setattr(stt.sr, "Microphone", boom)
    args = stt.build_parser().parse_args([])
    with pytest.raises(stt.STTError):
        stt.run_microphone(args, stt.make_recognizer(None, 0.8))