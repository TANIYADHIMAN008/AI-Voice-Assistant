"""Settings, read from environment variables (and the .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

STT_CHOICES = ("auto", "google", "openai", "deepgram")
TTS_CHOICES = ("auto", "pyttsx3", "gtts", "elevenlabs")


class ConfigError(ValueError):
    """A setting has an invalid value (reported at start-up)."""


@dataclass(frozen=True)
class Settings:
    llm_provider: str | None = None        # anthropic | openai (None = LLM_PROVIDER or anthropic)
    llm_model: str | None = None
    stt_provider: str = "auto"
    tts_provider: str = "auto"
    assistant_name: str = "Mitra"
    history_messages: int = 10             # conversation memory: last N messages per session
    max_tokens: int = 150
    max_upload_mb: float = 10.0            # largest accepted audio upload
    session_ttl_seconds: int = 3600        # idle sessions are forgotten after this long
    max_sessions: int = 1000
    access_key: str | None = None          # if set, every call except /health needs X-API-Key
    cors_origins: tuple[str, ...] = ("*",)
    log_level: str = "INFO"
    log_format: str = "text"               # text | json

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if env is None else env

        def text(name: str, default: str) -> str:
            return (env.get(name) or default).strip()

        def number(name: str, default, kind=int, minimum=1):
            raw = (env.get(name) or "").strip()
            if not raw:
                return default
            try:
                value = kind(raw)
            except ValueError:
                raise ConfigError(f"{name} must be a number, got '{raw}'.") from None
            if value < minimum:
                raise ConfigError(f"{name} must be at least {minimum}, got {value}.")
            return value

        stt, tts = text("STT_PROVIDER", "auto").lower(), text("TTS_PROVIDER", "auto").lower()
        if stt not in STT_CHOICES:
            raise ConfigError(f"STT_PROVIDER must be one of {', '.join(STT_CHOICES)}, got '{stt}'.")
        if tts not in TTS_CHOICES:
            raise ConfigError(f"TTS_PROVIDER must be one of {', '.join(TTS_CHOICES)}, got '{tts}'.")
        fmt = text("LOG_FORMAT", "text").lower()
        if fmt not in ("text", "json"):
            raise ConfigError(f"LOG_FORMAT must be 'text' or 'json', got '{fmt}'.")

        return cls(
            llm_provider=(env.get("LLM_PROVIDER") or "").strip().lower() or None,
            llm_model=(env.get("LLM_MODEL") or "").strip() or None,
            stt_provider=stt, tts_provider=tts,
            assistant_name=text("ASSISTANT_NAME", "Mitra"),
            history_messages=number("HISTORY_MESSAGES", 10, minimum=0),
            max_tokens=number("MAX_TOKENS", 150),
            max_upload_mb=number("MAX_UPLOAD_MB", 10.0, kind=float, minimum=0.1),
            session_ttl_seconds=number("SESSION_TTL_SECONDS", 3600),
            max_sessions=number("MAX_SESSIONS", 1000),
            access_key=(env.get("API_ACCESS_KEY") or "").strip() or None,
            cors_origins=tuple(o.strip() for o in text("CORS_ORIGINS", "*").split(",") if o.strip()),
            log_level=text("LOG_LEVEL", "INFO").upper(),
            log_format=fmt,
        )