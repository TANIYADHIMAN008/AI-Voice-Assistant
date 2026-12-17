"""Run with: pytest -q   (no microphone, speaker or internet needed)."""
import random
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import intents  # noqa: E402
import weather  # noqa: E402
from intents import Context, Intent, RuleBasedAgent  # noqa: E402

FIXED_NOW = datetime(2026, 12, 16, 15, 5)  # a Wednesday, 3:05 PM


def make_agent(weather_fn=None, seed=0):
    fake = weather_fn or (lambda city: weather.WeatherReport(city, 24.4, 0))
    ctx = Context(now=lambda: FIXED_NOW, rng=random.Random(seed), weather_fn=fake)
    return RuleBasedAgent(ctx)


@pytest.mark.parametrize("text,intent", [
    ("hello", "greeting"), ("Hi there", "greeting"), ("नमस्ते", "greeting"), ("good morning", "greeting"),
    ("how are you", "how_are_you"), ("hello how are you", "how_are_you"), ("आप कैसे हैं", "how_are_you"),
    ("what is your name", "name"), ("who are you", "name"), ("तुम्हारा नाम क्या है", "name"),
    ("what time is it", "time"), ("what's the time", "time"), ("समय क्या हुआ है", "time"), ("कितने बजे हैं", "time"),
    ("what is the date today", "date"), ("what day is it", "date"),
    ("आज की तारीख क्या है", "date"), ("आज कौन सा दिन है", "date"),
    ("tell me a joke", "joke"), ("make me laugh", "joke"), ("एक चुटकुला सुनाओ", "joke"),
    ("what's the weather in Mumbai", "weather"), ("is it going to rain", "weather"),
    ("दिल्ली का मौसम कैसा है", "weather"), ("help me with the weather", "weather"),
    ("what is 5 plus 3", "calculate"), ("10 divided by 4", "calculate"),
    ("7 x 6", "calculate"), ("5 जोड़ 3", "calculate"),
    ("flip a coin", "flip_coin"), ("heads or tails", "flip_coin"), ("सिक्का उछालो", "flip_coin"),
    ("what can you do", "help"), ("help", "help"), ("मदद करो", "help"),
    ("blah blah", "fallback"), ("this is nothing", "fallback"), ("", "fallback"),
])
def test_intent_matching(text, intent):
    assert make_agent().respond(text).intent == intent


def test_keywords_match_whole_words_only():
    # "hi" is inside "this" and "which"; it must not trigger the greeting.
    assert make_agent().respond("this which").intent == "fallback"


def test_time_english_and_hindi():
    agent = make_agent()
    assert agent.respond("what time is it").text == "It is 3:05 PM."
    assert agent.respond("समय क्या हुआ है").text == "अभी दोपहर के 3 बजकर 5 मिनट हुए हैं।"


def test_date_english_and_hindi():
    agent = make_agent()
    assert agent.respond("what is the date").text == "Today is Wednesday, 16 December 2026."
    assert agent.respond("आज की तारीख क्या है").text == "आज बुधवार है, 16 दिसंबर 2026।"


def test_name_uses_context_name():
    ctx = Context(name="Asha")
    assert "Asha" in RuleBasedAgent(ctx).respond("what is your name").text


@pytest.mark.parametrize("text,expected", [
    ("what is 5 plus 3", "5 plus 3 is 8."),
    ("10 divided by 4", "10 divided by 4 is 2.5."),
    ("7 x 6", "7 times 6 is 42."),
    ("9 minus 12", "9 minus 12 is -3."),
    ("1 divided by 3", "1 divided by 3 is 0.33."),
    ("5 जोड़ 3", "5 जोड़ 3 बराबर 8 है।"),
])
def test_calculator(text, expected):
    assert make_agent().respond(text).text == expected


def test_calculator_edge_cases():
    agent = make_agent()
    assert "zero" in agent.respond("5 divided by 0").text
    assert "5 plus 3" in agent.respond("calculate").text   # asks for a sum


def test_joke_and_coin_use_the_injected_rng():
    a, b = make_agent(seed=1), make_agent(seed=1)
    assert a.respond("tell me a joke").text == b.respond("tell me a joke").text
    assert a.respond("tell me a joke").text in intents.JOKES["en"]
    assert a.respond("चुटकुला").text in intents.JOKES["hi"]
    assert a.respond("flip a coin").text in {"It is heads!", "It is tails!"}


@pytest.mark.parametrize("text,city", [
    ("what's the weather in Mumbai", "Mumbai"),
    ("what is the weather like in new delhi today", "New Delhi"),
    ("is it raining in london right now", "London"),
    ("weather today", None),
    ("is it raining in the morning", None),
    ("मुंबई का मौसम कैसा है", "मुंबई"),
    ("आज का मौसम", None),
])
def test_extract_city(text, city):
    assert intents.extract_city(text) == city


def test_weather_uses_asked_city_or_default():
    calls = []

    def fake(city):
        calls.append(city)
        return weather.WeatherReport(city, 24.4, 0)

    agent = make_agent(fake)
    reply = agent.respond("weather in Mumbai").text
    agent.respond("what is the weather")
    assert calls == ["Mumbai", "Delhi"]
    assert reply == "In Mumbai it is 24 degrees Celsius. Conditions are clear sky."


def test_weather_failures_are_spoken_not_raised():
    def offline(city):
        raise weather.WeatherError("offline")

    def unknown(city):
        raise weather.CityNotFound(city)

    assert "could not reach" in make_agent(offline).respond("weather").text
    assert "could not find a city" in make_agent(unknown).respond("weather in Atlantis").text
    assert "मौसम की जानकारी" in make_agent(offline).respond("मौसम").text


def test_buggy_handler_does_not_crash_the_agent():
    def boom(ctx, text, lang):
        raise RuntimeError("bug")

    agent = RuleBasedAgent(intents=[Intent("boom", ("boom",), boom)])
    response = agent.respond("boom")
    assert response.intent == "error" and "something went wrong" in response.text


def test_nukta_spelling_variants_match():
    # Speech engines spell मज़ाक with or without the nukta dot.
    assert make_agent().respond("मज़ाक सुनाओ").intent == "joke"
    assert make_agent().respond("मजाक सुनाओ").intent == "joke"