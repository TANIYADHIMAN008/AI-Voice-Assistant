
"""Voice-loop tests with a fake microphone, speaker, clock and LLM."""

import sys
from pathlib import Path

import pytest
import speech_recognition as sr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import llm  # noqa: E402
from llm_agent import (
    Heard,
    LLMVoiceAgent,
    Timing,
    stt,
    tts,
    wants_to_exit,
)  # noqa: E402


class FakeLLM:
    """Replies 'reply N' and records exactly what it was sent."""

    def __init__(self, errors=None):
        self.calls = []
        self.errors = list(errors or [])

    def reply(self, messages, system):
        self.calls.append((list(messages), system))

        if self.errors:
            error = self.errors.pop(0)
            if error:
                raise error

        return f"reply {len(self.calls)}"


def make_agent(events, llm_client=None, speak=None, clock=None, **kwargs):
    queue = list(events)
    spoken = []

    def listen():
        item = queue.pop(0)

        if isinstance(item, BaseException):
            raise item

        return item if isinstance(item, Heard) else Heard(item)

    def default_speak(text, on_start):
        on_start()
        spoken.append(text)

    client = llm_client or FakeLLM()

    agent = LLMVoiceAgent(
        listen,
        speak or default_speak,
        client,
        llm.Conversation(10),
        system_prompt=lambda: "SYSTEM",
        **({"clock": clock} if clock else {}),
        **kwargs,
    )

    return agent, client, spoken


# ------------------------------------------------------------------
# Exit detection
# ------------------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("exit", True),
    ("please exit", True),
    ("एक्ज़िट", True),
    ("बंद करो", True),
    ("exit you can leave", True),
    ("I want to exit the building", False),
    ("what is the exit rate", False),
    ("hello", False),
    ("", False),
])
def test_wants_to_exit(text, expected):
    assert wants_to_exit(text) is expected


# ------------------------------------------------------------------
# Conversation memory
# ------------------------------------------------------------------

def test_six_turn_conversation_with_memory():
    questions = [f"question {i}" for i in range(1, 7)]

    agent, client, spoken = make_agent(questions + ["exit"])

    assert agent.run() == 0

    assert spoken[1:7] == [
        f"reply {i}" for i in range(1, 7)
    ]

    assert spoken[-1] == "Goodbye!"

    first = client.calls[0]
    second = client.calls[1]
    last = client.calls[5]

    assert first[0] == [
        {"role": "user", "content": "question 1"}
    ]

    assert second[0] == [
        {"role": "user", "content": "question 1"},
        {"role": "assistant", "content": "reply 1"},
        {"role": "user", "content": "question 2"},
    ]

    assert len(last[0]) == 11
    assert last[0][0]["content"] == "question 1"

    assert all(call[1] == "SYSTEM" for call in client.calls)


def test_memory_window_drops_old_messages():
    agent, client, _ = make_agent(
        [f"q{i}" for i in range(1, 8)] + ["exit"]
    )

    agent.conversation = llm.Conversation(4)
    agent.run()

    assert [
        m["content"] for m in client.calls[-1][0]
    ] == ["q5", "reply 5", "q6", "reply 6", "q7"]


# ------------------------------------------------------------------
# Latency
# ------------------------------------------------------------------

def test_latency_breakdown_is_computed_from_timestamps():
    # Speech ended at 8.0, STT finished 9.1,
    # model finished 10.0, audio started 10.7.

    heard = Heard(
        "hello",
        endpoint_s=0.8,
        speech_end=8.0,
        stt_done=9.1,
    )

    ticks = iter([10.0, 10.7])

    agent, _, _ = make_agent(
        [heard, "exit"],
        clock=lambda: next(ticks),
    )

    agent.run()

    timing = agent.timings[0]

    assert (timing.endpoint, timing.stt) == (
        0.8,
        pytest.approx(1.1),
    )

    assert timing.llm == pytest.approx(0.9)
    assert timing.tts == pytest.approx(0.7)
    assert timing.total == pytest.approx(3.5)


# ------------------------------------------------------------------
# Summary and CSV logging
# ------------------------------------------------------------------

def test_summary_and_csv_log(tmp_path, capsys):
    path = tmp_path / "chat.csv"

    agent, _, _ = make_agent(
        ["a", "b", "exit"],
        log_path=path,
    )

    agent.run()

    output = capsys.readouterr().out

    assert "Latency over 2 turn(s)" in output
    assert "median" in output

    lines = path.read_text(
        encoding="utf-8"
    ).splitlines()

    assert lines[0].startswith(
        "turn,user,reply,wait_s,stt_s,llm_s,tts_s,total_s"
    )

    assert len(lines) == 3


# ------------------------------------------------------------------
# Gemini LLM error handling
# ------------------------------------------------------------------

def test_temporary_llm_error_gets_spoken_apology_and_is_not_remembered():
    agent, client, spoken = make_agent(
        ["q1", "q2", "exit"],
        llm_client=FakeLLM(
            errors=[llm.LLMError("net down")]
        ),
    )

    assert agent.run() == 0

    assert "having trouble thinking" in spoken[1]

    # Failed q1 must not be stored in conversation memory.
    assert client.calls[1][0] == [
        {"role": "user", "content": "q2"}
    ]


def test_fatal_llm_error_stops_the_agent():
    agent, _, _ = make_agent(
        ["q1", "q2"],
        llm_client=FakeLLM(
            errors=[
                llm.LLMError("bad key", fatal=True)
            ]
        ),
    )

    assert agent.run() == 1


def test_too_many_consecutive_llm_errors_stop_the_agent():
    errors = [llm.LLMError("x")] * 3

    agent, _, _ = make_agent(
        ["a", "b", "c"],
        llm_client=FakeLLM(errors=errors),
        max_errors=3,
    )

    assert agent.run() == 1


# ------------------------------------------------------------------
# Speech recognition
# ------------------------------------------------------------------

def test_speech_recognition_problems_do_not_reach_the_llm():
    events = [
        sr.WaitTimeoutError(),
        sr.UnknownValueError(),
        "   ",
        "hello",
        "exit",
    ]

    agent, client, spoken = make_agent(events)

    assert agent.run() == 0

    assert "Sorry, I did not catch that." in spoken
    assert len(client.calls) == 1

    agent, _, _ = make_agent(
        [stt.STTError("offline")] * 2,
        max_errors=2,
    )

    assert agent.run() == 1


# ------------------------------------------------------------------
# Text-to-speech
# ------------------------------------------------------------------

def test_tts_failure_does_not_stop_the_loop_or_record_latency():

    def broken_speak(text, on_start):
        raise tts.TTSError("no audio device")

    agent, client, _ = make_agent(
        ["hello", "exit"],
        speak=broken_speak,
    )

    assert agent.run() == 0
    assert len(client.calls) == 1
    assert agent.timings == []


# ------------------------------------------------------------------
# Text mode
# ------------------------------------------------------------------

def test_typed_mode_ends_at_eof():
    agent, _, _ = make_agent(
        ["hello", EOFError()],
        text_mode=True,
    )

    assert agent.run() == 0


# ------------------------------------------------------------------
# Gemini API key validation
# ------------------------------------------------------------------

def test_missing_key_stops_before_the_microphone_opens(
    monkeypatch,
    capsys,
):
    import llm_agent

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_PROVIDER", raising=False)

    # Ignore any actual .env file during this test.
    monkeypatch.setattr(
        llm_agent.llm,
        "load_env",
        lambda: None,
    )

    assert llm_agent.main(["--text"]) == 1

    assert (
        "GEMINI_API_KEY is missing"
        in capsys.readouterr().err
    )
