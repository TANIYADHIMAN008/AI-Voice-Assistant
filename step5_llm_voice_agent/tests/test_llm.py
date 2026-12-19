
"""Gemini LLM layer tests. No internet or API key needed."""

import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import llm  # noqa: E402


# -----------------------------------------------------------------
# Settings
# -----------------------------------------------------------------

def test_settings_defaults_to_gemini():
    s = llm.load_settings(env={"GEMINI_API_KEY": "k"})
    assert s.provider == "gemini"
    assert s.api_key == "k"
    assert s.model == llm.DEFAULT_MODELS["gemini"]


def test_settings_gemini_and_model_override():
    env = {
        "LLM_PROVIDER": "gemini",
        "GEMINI_API_KEY": "k",
        "LLM_MODEL": "my-model",
    }
    s = llm.load_settings(env=env)

    assert (s.provider, s.model) == ("gemini", "my-model")

    s2 = llm.load_settings(
        "gemini",
        "cli-model",
        env={"GEMINI_API_KEY": "k"},
    )
    assert s2.model == "cli-model"


def test_missing_key_is_a_clear_fatal_error():
    with pytest.raises(llm.LLMError) as err:
        llm.load_settings(env={})

    assert err.value.fatal
    assert "GEMINI_API_KEY" in str(err.value)
    assert ".env" in str(err.value)


def test_placeholder_key_is_rejected():
    with pytest.raises(llm.LLMError):
        llm.load_settings(
            env={"GEMINI_API_KEY": "your-gemini-api-key-here"}
        )


def test_unknown_provider():
    with pytest.raises(llm.LLMError):
        llm.load_settings("bard", env={})


def test_no_api_key_in_source_files():
    root = Path(__file__).resolve().parents[1]

    for name in ("llm.py", "llm_agent.py"):
        text = (root / name).read_text(encoding="utf-8")
        assert "sk-" not in text


# -----------------------------------------------------------------
# System prompt
# -----------------------------------------------------------------

def test_system_prompt_is_filled_in():
    prompt = llm.build_system_prompt(
        llm.DEFAULT_SYSTEM_PROMPT,
        "Mitra",
        datetime(2026, 12, 17, 9, 30),
    )

    assert "Mitra" in prompt
    assert "Thursday, 17 December 2026, 09:30 AM" in prompt
    assert "{name}" not in prompt
    assert "{now}" not in prompt


# -----------------------------------------------------------------
# Conversation memory
# -----------------------------------------------------------------

def test_memory_keeps_only_last_n_messages():
    conv = llm.Conversation(max_messages=4)

    for i in range(1, 5):
        conv.add_exchange(f"q{i}", f"a{i}")

    sent = conv.messages_for("q5")

    assert [m["content"] for m in sent] == [
        "q3", "a3", "q4", "a4", "q5"
    ]
    assert len(conv) == 4


def test_memory_roles_alternate_and_start_with_user():
    conv = llm.Conversation(max_messages=3)

    conv.add_exchange("q1", "a1")
    conv.add_exchange("q2", "a2")

    sent = conv.messages_for("q3")

    assert sent[0]["role"] == "user"

    roles = [m["role"] for m in sent]
    assert all(a != b for a, b in zip(roles, roles[1:]))


def test_messages_for_does_not_store_question():
    conv = llm.Conversation(10)

    conv.messages_for("hello")

    assert len(conv) == 0


def test_memory_can_be_disabled_or_cleared():
    conv = llm.Conversation(0)
    conv.add_exchange("q", "a")

    assert conv.messages_for("x") == [
        {"role": "user", "content": "x"}
    ]

    conv = llm.Conversation(10)
    conv.add_exchange("q", "a")
    conv.clear()

    assert len(conv) == 0


# -----------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("Hello there. This is cut off mid", "Hello there."),
    ("All done!", "All done!"),
    ("no punctuation at all", "no punctuation at all"),
    ("नमस्ते। आप कैसे", "नमस्ते।"),
])
def test_trim_incomplete(text, expected):
    assert llm.trim_incomplete(text) == expected


# -----------------------------------------------------------------
# Fake Gemini client
# -----------------------------------------------------------------

class FakeGemini:
    def __init__(self, response_text="Hello.", finish_reason="STOP",
                 error=None):
        self.calls = []
        self.response_text = response_text
        self.finish_reason = finish_reason
        self.error = error
        self.models = self

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)

        if self.error:
            raise self.error

        candidate = SimpleNamespace(
            finish_reason=self.finish_reason
        )

        return SimpleNamespace(
            text=self.response_text,
            candidates=[candidate],
        )


class FakeTypes:
    class HttpOptions:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class GenerateContentConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs


def make_fake_gemini(response_text="Hello.", finish_reason="STOP",
                     error=None):
    fake = FakeGemini(
        response_text=response_text,
        finish_reason=finish_reason,
        error=error,
    )

    client = llm.GeminiClient.__new__(llm.GeminiClient)
    client._types = FakeTypes
    client._client = SimpleNamespace(models=fake)
    client.model = "gemini-test"
    client.max_tokens = 99

    return client, fake


# -----------------------------------------------------------------
# Gemini tests
# -----------------------------------------------------------------

def test_gemini_success_sends_system_messages_and_limit():
    client, fake = make_fake_gemini("Hi there.")

    out = client.reply(
        [{"role": "user", "content": "hello"}],
        "SYSTEM",
    )

    assert out == "Hi there."

    call = fake.calls[0]

    assert call["model"] == "gemini-test"
    assert call["config"].kwargs["system_instruction"] == "SYSTEM"
    assert call["config"].kwargs["max_output_tokens"] == 99

    assert call["contents"] == [{
        "role": "user",
        "parts": [{"text": "hello"}],
    }]


def test_gemini_converts_assistant_role_to_model():
    client, fake = make_fake_gemini("Hello again.")

    messages = [
        {"role": "user", "content": "Hi"},
        {"role": "assistant", "content": "Hello"},
        {"role": "user", "content": "How are you?"},
    ]

    client.reply(messages, "SYSTEM")

    contents = fake.calls[0]["contents"]

    assert [item["role"] for item in contents] == [
        "user", "model", "user"
    ]


def test_gemini_truncated_reply_is_trimmed():
    client, _ = make_fake_gemini(
        "One. Two is cut",
        finish_reason="MAX_TOKENS",
    )

    assert client.reply([], "SYSTEM") == "One."


def test_gemini_empty_reply_is_error():
    client, _ = make_fake_gemini("")

    with pytest.raises(llm.LLMError):
        client.reply([], "SYSTEM")


def test_gemini_api_error_is_mapped():
    client, fake = make_fake_gemini(error=RuntimeError("network failure"))

    with pytest.raises(llm.LLMError) as err:
        client.reply([], "SYSTEM")

    assert "Gemini API error" in str(err.value)
    assert not err.value.fatal


def test_make_client_creates_gemini_client():
    settings = llm.Settings(
        provider="gemini",
        model="gemini-test",
        api_key="test-key",
    )

    # The SDK is only needed when the client is actually constructed.
    # Test the factory by replacing its client class.
    original = llm.GeminiClient

    class FakeClient:
        def __init__(self, api_key, model, max_tokens=150):
            self.api_key = api_key
            self.model = model
            self.max_tokens = max_tokens

    try:
        llm.GeminiClient = FakeClient
        client = llm.make_client(settings, max_tokens=99)

        assert client.api_key == "test-key"
        assert client.model == "gemini-test"
        assert client.max_tokens == 99
    finally:
        llm.GeminiClient = original
