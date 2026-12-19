
"""
Gemini LLM layer for the voice assistant (Step 5).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from typing import Mapping, Protocol


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class LLMError(RuntimeError):
    """Any problem communicating with the language model."""

    def __init__(self, message: str, fatal: bool = False) -> None:
        super().__init__(message)
        self.fatal = fatal


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

DEFAULT_MODELS = {
    "gemini": "gemini-2.5-flash",
}

KEY_VARS = {
    "gemini": "GEMINI_API_KEY",
}


@dataclass
class Settings:
    provider: str
    model: str
    api_key: str


def load_env() -> None:
    """Load environment variables from .env."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return

    load_dotenv()


def load_settings(
    provider: str | None = None,
    model: str | None = None,
    env: Mapping[str, str] | None = None,
) -> Settings:
    """Resolve provider, model and API key."""

    env = os.environ if env is None else env

    provider = (
        provider or env.get("LLM_PROVIDER") or "gemini"
    ).lower()

    if provider not in DEFAULT_MODELS:
        raise LLMError(
            f"Unknown provider '{provider}'. "
            "Use: gemini.",
            fatal=True,
        )

    key_var = KEY_VARS[provider]
    api_key = (env.get(key_var) or "").strip()

    if not api_key or api_key == "your-gemini-api-key-here":
        raise LLMError(
            f"{key_var} is missing. Add your key to the .env file.",
            fatal=True,
        )

    model = model or env.get("LLM_MODEL") or DEFAULT_MODELS[provider]

    return Settings(provider, model, api_key)


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

DEFAULT_SYSTEM_PROMPT = """\
You are {name}, a friendly voice assistant. You are talking with the user
out loud: their words reach you through speech recognition, and your reply
is read aloud by a text-to-speech voice.

How to answer:
- Keep it short: one to three sentences, about 40 words at most,
  unless the user asks for more detail.
- Speak naturally, like a helpful friend.
- Plain spoken text only: no markdown, bullet points, headings,
  emojis, code blocks or links.
- Reply in the language the user spoke: English or Hindi.
  Use Devanagari script for Hindi.
- If something is unclear, ask one short clarifying question.
- You cannot look up live weather, news or prices.
- Be honest. If you do not know something, say so.

Current date and time: {now}.
"""


def build_system_prompt(
    template: str,
    name: str,
    now: datetime,
) -> str:
    """Fill in the assistant's name and current date/time."""

    return (
        template.replace("{name}", name)
        .replace(
            "{now}",
            now.strftime("%A, %d %B %Y, %I:%M %p"),
        )
    )


# ---------------------------------------------------------------------------
# Conversation memory
# ---------------------------------------------------------------------------

class Conversation:
    """Stores the last N user and assistant messages."""

    def __init__(self, max_messages: int = 10) -> None:
        self.max_messages = max(0, max_messages)
        self._history: list[dict] = []

    def messages_for(self, user_text: str) -> list[dict]:
        """Return conversation history plus the new user message."""

        history = (
            self._history[-self.max_messages:]
            if self.max_messages
            else []
        )

        while history and history[0]["role"] != "user":
            history = history[1:]

        return history + [
            {"role": "user", "content": user_text}
        ]

    def add_exchange(self, user_text: str, reply: str) -> None:
        """Save a completed question and answer."""

        self._history.extend([
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": reply},
        ])

        if self.max_messages:
            self._history = self._history[-self.max_messages:]
        else:
            self._history = []

    def clear(self) -> None:
        self._history.clear()

    def __len__(self) -> int:
        return len(self._history)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def trim_incomplete(text: str) -> str:
    """Remove an incomplete final sentence."""

    text = text.strip()

    if not text or text[-1] in ".!?।":
        return text

    cut = max(text.rfind(c) for c in ".!?।")

    return text[:cut + 1] if cut > 0 else text


class LLMClient(Protocol):
    def reply(self, messages: list[dict], system: str) -> str:
        ...


# ---------------------------------------------------------------------------
# Google Gemini
# ---------------------------------------------------------------------------

class GeminiClient:
    """Communicates with Google's Gemini API."""

    def __init__(
        self,
        api_key: str,
        model: str,
        max_tokens: int = 150,
        timeout: float = 20.0,
        client=None,
    ) -> None:

        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise LLMError(
                "The google-genai package is missing. "
                "Run: pip install google-genai",
                fatal=True,
            ) from exc

        self._types = types
        self.model = model
        self.max_tokens = max_tokens

        try:
            self._client = client or genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(
                    timeout=int(timeout * 1000)
                ),
            )
        except Exception as exc:
            raise LLMError(
                f"Could not initialize Gemini client: {exc}",
                fatal=True,
            ) from exc

    def reply(self, messages: list[dict], system: str) -> str:
        """Send conversation history to Gemini and return its reply."""

        contents = []

        for message in messages:
            role = (
                "model"
                if message["role"] == "assistant"
                else "user"
            )

            contents.append({
                "role": role,
                "parts": [{"text": message["content"]}],
            })

        try:
            response = self._client.models.generate_content(
                model=self.model,
                contents=contents,
                config=self._types.GenerateContentConfig(
                    system_instruction=system,
                    max_output_tokens=self.max_tokens,
                ),
            )

        except Exception as exc:
            status = getattr(exc, "code", None)
            if status is None:
                status = getattr(exc, "status_code", None)

            error_text = str(exc).lower()

            if status in (400, 401, 403) or any(
                word in error_text
                for word in ("api key", "permission", "unauthorized")
            ):
                raise LLMError(
                    "Gemini rejected the API key or request. "
                    "Check your GEMINI_API_KEY and API access.",
                    fatal=True,
                ) from exc

            if status == 404 or "not found" in error_text:
                raise LLMError(
                    f"Gemini model '{self.model}' was not found. "
                    "Check the model name.",
                    fatal=True,
                ) from exc

            if status == 429 or "rate limit" in error_text:
                raise LLMError(
                    "Gemini rate limit reached. Please wait and try again."
                ) from exc

            raise LLMError(
                f"Gemini API error: {exc}"
            ) from exc

        text = (response.text or "").strip()

        if not text:
            raise LLMError("Gemini returned an empty reply.")

        candidates = getattr(response, "candidates", None) or []
        finish_reason = ""

        if candidates:
            finish_reason = str(
                getattr(candidates[0], "finish_reason", "")
            ).upper()

        if "MAX_TOKENS" in finish_reason:
            return trim_incomplete(text)

        return text


# ---------------------------------------------------------------------------
# Client factory
# ---------------------------------------------------------------------------

def make_client(
    settings: Settings,
    max_tokens: int = 150,
) -> LLMClient:

    if settings.provider != "gemini":
        raise LLMError(
            f"Unsupported provider: {settings.provider}",
            fatal=True,
        )

    return GeminiClient(
        settings.api_key,
        settings.model,
        max_tokens=max_tokens,
    )
