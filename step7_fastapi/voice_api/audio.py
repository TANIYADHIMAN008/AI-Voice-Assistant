"""Turn an uploaded audio file into something the STT providers accept.

Providers want a `speech_recognition.AudioData`. WAV files are read directly.
Anything else (webm/opus from a browser microphone, mp3, m4a, ogg ...) is
converted with ffmpeg, if it is installed.
"""

from __future__ import annotations

import io
import subprocess
import tempfile
import wave
from pathlib import Path

import speech_recognition as sr


class UnsupportedAudio(Exception):
    """The upload is not audio we can read."""


def is_wav(data: bytes) -> bool:
    return data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def ffmpeg_to_wav(data: bytes, timeout: float = 30.0) -> bytes:
    """Convert any audio to 16 kHz mono WAV. ffmpeg writes to a real file so the
    WAV header has the correct length (a pipe would leave it unknown)."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.wav"
        try:
            run = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
                 "-ac", "1", "-ar", "16000", "-f", "wav", str(out)],
                input=data, capture_output=True, timeout=timeout)
        except FileNotFoundError:
            raise UnsupportedAudio(
                "This audio is not a WAV file and ffmpeg is not installed on the server. "
                "Upload a WAV file or install ffmpeg.") from None
        except subprocess.TimeoutExpired:
            raise UnsupportedAudio("Converting the audio took too long.") from None
        if run.returncode != 0 or not out.exists():
            raise UnsupportedAudio("The upload could not be decoded as audio.")
        return out.read_bytes()


def decode_audio(data: bytes) -> sr.AudioData:
    """Bytes of any common audio format -> AudioData. Raises UnsupportedAudio."""
    wav = data if is_wav(data) else ffmpeg_to_wav(data)
    try:
        with sr.AudioFile(io.BytesIO(wav)) as source:
            audio = sr.Recognizer().record(source)
    except (ValueError, EOFError, wave.Error):
        raise UnsupportedAudio("The upload is not a valid PCM WAV file.") from None
    if not audio.frame_data:
        raise UnsupportedAudio("The audio is empty.")
    return audio


def audio_seconds(audio: sr.AudioData) -> float:
    return len(audio.frame_data) / (audio.sample_rate * audio.sample_width)