
"""
Speech providers for Step 6: Better STT and TTS
================================================

One interface per direction, allowing the benchmark and voice agent
to switch providers using command-line arguments.

Speech-to-text:
    google    Google Web Speech (Step 2)
    openai    OpenAI speech-to-text
    deepgram  Deepgram Nova

Text-to-speech:
    pyttsx3     Offline OS voice (Step 1)
    gtts        Google TTS (Step 1)
    elevenlabs  ElevenLabs TTS

External providers use HTTPS requests.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Mapping

import requests


# ---------------------------------------------------------------------------
# Import Step 1 and Step 2 modules
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parents[1]

for folder in ("step1_tts", "step2_stt"):
    folder_path = str(ROOT / folder)
    if folder_path not in sys.path:
        sys.path.insert(0, folder_path)

import speech_recognition as sr  # noqa: E402
import stt  # noqa: E402
import tts  # noqa: E402


# ---------------------------------------------------------------------------
# Pricing information (USD)
# Check provider pricing pages before relying on these estimates.
# ---------------------------------------------------------------------------

STT_PRICE_PER_MIN = {
    "gpt-transcribe": 0.0045,
    "whisper-1": 0.006,
    "nova-3": 0.0043,
    "nova-2": 0.0043,
}

TTS_PRICE_PER_1K_CHARS = {
    "eleven_flash_v2_5": 0.04,
    "eleven_turbo_v2_5": 0.04,
    "eleven_multilingual_v2": 0.08,
}


# ---------------------------------------------------------------------------
# API endpoints and defaults
# ---------------------------------------------------------------------------

OPENAI_STT_URL = "https://api.openai.com/v1/audio/transcriptions"
DEEPGRAM_URL = "https://api.deepgram.com/v1/listen"

ELEVENLABS_URL = (
    "https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
)

DEFAULT_ELEVENLABS_VOICE = "21m00Tcm4TlvDq8ikWAM"

STT_NAMES = ("google", "openai", "deepgram")
TTS_NAMES = ("pyttsx3", "gtts", "elevenlabs")


# ---------------------------------------------------------------------------
# Environment configuration
# ---------------------------------------------------------------------------

def load_env() -> None:
    """
    Load Step 6 environment variables from this folder's .env file.

    Using an explicit path means this works whether Python is launched
    from the repository root or from the Step 6 folder.
    """

    try:
        from dotenv import load_dotenv
    except ImportError:
        return

    env_file = Path(__file__).resolve().parent / ".env"

    load_dotenv(dotenv_path=env_file, override=False)


# ---------------------------------------------------------------------------
# Shared HTTP helper
# ---------------------------------------------------------------------------

def _request(
    error_cls,
    label: str,
    method: str,
    url: str,
    timeout: float = 30.0,
    **kwargs,
):
    """Send an HTTP request and convert service failures into clear errors."""

    try:
        response = requests.request(
            method,
            url,
            timeout=timeout,
            **kwargs,
        )

    except requests.RequestException as exc:
        raise error_cls(
            f"{label}: cannot reach the service. "
            f"Check your internet connection: {exc}"
        ) from exc

    code = response.status_code

    if code in (401, 403):
        raise error_cls(
            f"{label}: API key was rejected (HTTP {code}). "
            "Check your .env configuration."
        )

    if code == 429:
        raise error_cls(
            f"{label}: rate limit or quota reached (HTTP 429)."
        )

    if code >= 400:
        message = getattr(response, "text", "") or ""
        raise error_cls(
            f"{label}: HTTP {code}: {message[:200]}"
        )

    return response


def _json(error_cls, label: str, response) -> dict:
    """Parse and validate a JSON response."""

    try:
        data = response.json()

    except ValueError as exc:
        raise error_cls(
            f"{label}: the reply was not valid JSON."
        ) from exc

    if not isinstance(data, dict):
        raise error_cls(
            f"{label}: unexpected reply format."
        )

    return data


def _short(language: str) -> str:
    """Convert a language tag such as en-IN into en."""

    return language.lower().split("-")[0]


def _wav16k(audio: sr.AudioData) -> bytes:
    """Convert recorded audio into 16 kHz, 16-bit WAV format."""

    return audio.get_wav_data(
        convert_rate=16000,
        convert_width=2,
    )


# ===========================================================================
# Speech-to-text providers
# ===========================================================================

class STTProvider:
    """Base interface for speech-to-text providers."""

    name = "base"
    label = "base"
    price_per_min = 0.0

    def transcribe(
        self,
        audio: sr.AudioData,
        language: str,
    ) -> str:
        """
        Return recognized speech.

        Raises:
            sr.UnknownValueError: Speech could not be recognized.
            stt.STTError: External service or configuration failure.
        """

        raise NotImplementedError


class GoogleSTT(STTProvider):
    """Google Web Speech recognizer reused from Step 2."""

    name = "google"
    label = "google (step 2)"

    def __init__(self) -> None:
        self._recognizer = sr.Recognizer()

    def transcribe(
        self,
        audio: sr.AudioData,
        language: str,
    ) -> str:

        result = stt.transcribe(
            self._recognizer,
            audio,
            stt.resolve_language(language),
        )

        return result.text


class OpenAISTT(STTProvider):
    """OpenAI speech-to-text provider."""

    name = "openai"

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-transcribe",
    ) -> None:

        self.api_key = api_key
        self.model = model

        self.label = f"openai/{model}"

        self.price_per_min = STT_PRICE_PER_MIN.get(
            model,
            STT_PRICE_PER_MIN["gpt-transcribe"],
        )

    def transcribe(
        self,
        audio: sr.AudioData,
        language: str,
    ) -> str:

        response = _request(
            stt.STTError,
            self.label,
            "POST",
            OPENAI_STT_URL,
            headers={
                "Authorization": f"Bearer {self.api_key}",
            },
            files={
                "file": (
                    "speech.wav",
                    _wav16k(audio),
                    "audio/wav",
                ),
            },
            data={
                "model": self.model,
                "language": _short(language),
            },
        )

        data = _json(
            stt.STTError,
            self.label,
            response,
        )

        text = str(data.get("text", "")).strip()

        if not text:
            raise sr.UnknownValueError()

        return text


class DeepgramSTT(STTProvider):
    """Deepgram Nova speech-to-text provider."""

    name = "deepgram"

    def __init__(
        self,
        api_key: str,
        model: str = "nova-3",
    ) -> None:

        self.api_key = api_key
        self.model = model

        self.label = f"deepgram/{model}"

        self.price_per_min = STT_PRICE_PER_MIN.get(
            model,
            STT_PRICE_PER_MIN["nova-3"],
        )

    def transcribe(
        self,
        audio: sr.AudioData,
        language: str,
    ) -> str:

        response = _request(
            stt.STTError,
            self.label,
            "POST",
            DEEPGRAM_URL,
            params={
                "model": self.model,
                "language": _short(language),
                "smart_format": "true",
            },
            headers={
                "Authorization": f"Token {self.api_key}",
                "Content-Type": "audio/wav",
            },
            data=_wav16k(audio),
        )

        data = _json(
            stt.STTError,
            self.label,
            response,
        )

        try:
            text = (
                data["results"]["channels"][0]
                ["alternatives"][0]["transcript"]
                .strip()
            )

        except (
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
        ) as exc:

            raise stt.STTError(
                f"{self.label}: unexpected reply format."
            ) from exc

        if not text:
            raise sr.UnknownValueError()

        return text


# ===========================================================================
# Text-to-speech providers
# ===========================================================================

class TTSProvider:
    """Base interface for text-to-speech providers."""

    name = "base"
    label = "base"
    price_per_1k_chars = 0.0

    def synthesize(
        self,
        text: str,
        lang: str,
    ) -> tuple[bytes, str]:
        """
        Return generated audio as (audio_bytes, file_extension).

        Raises:
            tts.TTSError: Synthesis or service failure.
        """

        raise NotImplementedError


class LocalTTS(TTSProvider):
    """Wrap the Step 1 pyttsx3 and gTTS engines."""

    def __init__(self, kind: str) -> None:

        if kind == "pyttsx3":

            self._engine = tts.Pyttsx3Engine()
            self.ext = "wav"
            self.label = "pyttsx3 (step 1, offline)"

        elif kind == "gtts":

            self._engine = tts.GTTSEngine()
            self.ext = "mp3"
            self.label = "gtts (step 1)"

        else:

            raise tts.TTSError(
                f"Unknown local engine '{kind}'."
            )

        self.name = kind

    def synthesize(
        self,
        text: str,
        lang: str,
    ) -> tuple[bytes, str]:

        with tempfile.TemporaryDirectory() as tmp:

            path = Path(tmp) / f"out.{self.ext}"

            self._engine.save(
                text,
                lang,
                path,
            )

            return path.read_bytes(), self.ext


class ElevenLabsTTS(TTSProvider):
    """ElevenLabs text-to-speech provider."""

    name = "elevenlabs"

    def __init__(
        self,
        api_key: str,
        voice_id: str = DEFAULT_ELEVENLABS_VOICE,
        model: str = "eleven_flash_v2_5",
    ) -> None:

        self.api_key = api_key
        self.voice_id = voice_id
        self.model = model

        self.label = f"elevenlabs/{model}"

        self.price_per_1k_chars = TTS_PRICE_PER_1K_CHARS.get(
            model,
            0.08,
        )

    def synthesize(
        self,
        text: str,
        lang: str,
    ) -> tuple[bytes, str]:

        response = _request(
            tts.TTSError,
            self.label,
            "POST",
            ELEVENLABS_URL.format(
                voice_id=self.voice_id,
            ),
            params={
                "output_format": "mp3_44100_128",
            },
            headers={
                "xi-api-key": self.api_key,
                "Content-Type": "application/json",
            },
            json={
                "text": text,
                "model_id": self.model,
            },
        )

        if not response.content:
            raise tts.TTSError(
                f"{self.label}: the service returned no audio."
            )

        return response.content, "mp3"


# ---------------------------------------------------------------------------
# Audio playback
# ---------------------------------------------------------------------------

def play_bytes(
    audio: bytes,
    ext: str,
) -> None:
    """Play audio bytes using the existing Step 1 audio player."""

    with tempfile.TemporaryDirectory() as tmp:

        path = Path(tmp) / f"reply.{ext}"

        path.write_bytes(audio)

        tts.play_audio_file(path)


# ===========================================================================
# Provider factories and environment configuration
# ===========================================================================

def _key(
    env: Mapping[str, str],
    var: str,
    error_cls,
) -> str:
    """Read an API key or raise a clear configuration error."""

    value = (env.get(var) or "").strip()

    if not value:
        raise error_cls(
            f"{var} is missing. "
            "Add it to your .env file (see .env.example)."
        )

    return value


def default_stt_name(
    env: Mapping[str, str] | None = None,
) -> str:
    """Choose OpenAI, then Deepgram, otherwise Google."""

    env = os.environ if env is None else env

    for name, variable in (
        ("openai", "OPENAI_API_KEY"),
        ("deepgram", "DEEPGRAM_API_KEY"),
    ):

        if (env.get(variable) or "").strip():
            return name

    return "google"


def default_tts_name(
    env: Mapping[str, str] | None = None,
) -> str:
    """Choose ElevenLabs when its key exists, otherwise gTTS."""

    env = os.environ if env is None else env

    if (env.get("ELEVENLABS_API_KEY") or "").strip():
        return "elevenlabs"

    return "gtts"


def make_stt(
    name: str,
    env: Mapping[str, str] | None = None,
) -> STTProvider:

    env = os.environ if env is None else env

    if name == "auto":
        name = default_stt_name(env)

    if name == "google":
        return GoogleSTT()

    if name == "openai":

        return OpenAISTT(
            _key(env, "OPENAI_API_KEY", stt.STTError),
            env.get("OPENAI_STT_MODEL") or "gpt-transcribe",
        )

    if name == "deepgram":

        return DeepgramSTT(
            _key(env, "DEEPGRAM_API_KEY", stt.STTError),
            env.get("DEEPGRAM_MODEL") or "nova-3",
        )

    raise stt.STTError(
        f"Unknown STT provider '{name}'. "
        f"Choose from: auto, {', '.join(STT_NAMES)}."
    )


def make_tts(
    name: str,
    env: Mapping[str, str] | None = None,
) -> TTSProvider:

    env = os.environ if env is None else env

    if name == "auto":
        name = default_tts_name(env)

    if name in ("pyttsx3", "gtts"):
        return LocalTTS(name)

    if name == "elevenlabs":

        return ElevenLabsTTS(
            _key(env, "ELEVENLABS_API_KEY", tts.TTSError),
            env.get("ELEVENLABS_VOICE_ID")
            or DEFAULT_ELEVENLABS_VOICE,
            env.get("ELEVENLABS_MODEL")
            or "eleven_flash_v2_5",
        )

    raise tts.TTSError(
        f"Unknown TTS provider '{name}'. "
        f"Choose from: auto, {', '.join(TTS_NAMES)}."
    )


# ---------------------------------------------------------------------------
# Available provider lists
# ---------------------------------------------------------------------------

def available_stt(
    env: Mapping[str, str] | None = None,
) -> list[str]:
    """Return STT providers available with the current environment."""

    env = os.environ if env is None else env

    names = ["google"]

    names += [
        name
        for name, variable in (
            ("openai", "OPENAI_API_KEY"),
            ("deepgram", "DEEPGRAM_API_KEY"),
        )
        if (env.get(variable) or "").strip()
    ]

    return names


def available_tts(
    env: Mapping[str, str] | None = None,
) -> list[str]:
    """Return TTS providers available with the current environment."""

    env = os.environ if env is None else env

    names = ["pyttsx3", "gtts"]

    if (env.get("ELEVENLABS_API_KEY") or "").strip():
        names.append("elevenlabs")

    return names
