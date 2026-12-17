#!/usr/bin/env python3
"""
Rule-based "brain" of the voice agent  (Step 4)
===============================================

Pure text-in / text-out logic: no microphone, no speaker. That keeps it easy to
test, and later steps can swap this module for an LLM without touching the
audio code.

How matching works
------------------
1. The sentence is normalised (lower-case, punctuation removed, Hindi nukta
   dots removed) and split into words.
2. Every Intent owns keywords / phrases (English + Hindi). A keyword matches
   only as a WHOLE word or phrase (so "hi" does not fire inside "this").
3. Score = sum of the word-counts of matching keywords, so a specific phrase
   ("how are you" = 3) beats a generic word ("hello" = 1). An optional regex
   (used for arithmetic) adds 3.
4. Highest score wins; ties go to the intent listed first. Score 0 = fallback.
5. The reply is in Hindi if the user's sentence contains Devanagari, else English.

Try it:   python intents.py "what time is it" "दिल्ली का मौसम कैसा है"
"""

from __future__ import annotations

import logging
import operator
import random
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

import weather

log = logging.getLogger("intents")


# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
# Latin letters/digits + Devanagari (without the danda marks U+0964/5).
# Python's \w would split Hindi words at vowel signs, so we spell the range out.
_WORD = re.compile(r"[a-z0-9\u0900-\u0963\u0966-\u097F]+")


def normalize(text: str) -> str:
    """Lower-case and drop the Devanagari nukta, so 'ज़' == 'ज' and 'ड़' == 'ड'.
    (Speech engines spell these inconsistently.)"""
    return unicodedata.normalize("NFD", text.lower()).replace("\u093c", "")


def tokenize(text: str) -> str:
    """'What's the TIME?' -> 'what s the time'  (words joined by single spaces)."""
    return " ".join(_WORD.findall(normalize(text)))


def detect_language(text: str) -> str:
    return "hi" if _DEVANAGARI.search(text) else "en"


def pick(lang: str, en: str, hi: str) -> str:
    return hi if lang == "hi" else en


# --------------------------------------------------------------------------- #
# Context: everything a handler may need (injectable => testable)
# --------------------------------------------------------------------------- #
@dataclass
class Context:
    name: str = "Mitra"
    city: str = "Delhi"                                   # default city for weather
    now: Callable[[], datetime] = datetime.now            # clock
    rng: random.Random = field(default_factory=random.Random)
    weather_fn: Callable[[str], weather.WeatherReport] = weather.fetch_weather


@dataclass
class Response:
    intent: str   # which command matched ("fallback" if none)
    text: str     # what the agent says
    lang: str     # "en" or "hi"


Handler = Callable[[Context, str, str], str]  # (context, user text, language) -> reply


# --------------------------------------------------------------------------- #
# Data tables
# --------------------------------------------------------------------------- #
WEEKDAYS = {
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
}
MONTHS = {
    "en": ["January", "February", "March", "April", "May", "June", "July", "August",
           "September", "October", "November", "December"],
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त",
           "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
}
JOKES = {
    "en": (
        "Why did the computer go to the doctor? Because it caught a virus!",
        "Why do programmers prefer dark mode? Because light attracts bugs.",
        "Why was the math book sad? It had too many problems.",
        "What do you call a fake noodle? An impasta!",
        "I told my computer I needed a break, and now it keeps sending me vacation ads.",
    ),
    "hi": (
        "मरीज़ ने डॉक्टर से कहा: मुझे भूलने की बीमारी है। डॉक्टर ने पूछा: कब से? मरीज़ बोला: कब से क्या?",
        "टीचर ने पूछा: पानी को अंग्रेज़ी में क्या कहते हैं? छात्र बोला: वॉटर। टीचर: और बर्फ़? छात्र: सर, फ्रोज़न वॉटर!",
        "बच्चे ने कंप्यूटर से कहा: मुझे चाय पिलाओ। कंप्यूटर बोला: मेरे पास सिर्फ़ चिप्स हैं!",
        "अध्यापक ने पूछा: सबसे तेज़ क्या चलता है? छात्र बोला: सर, मोबाइल का इंटरनेट, जब बिल आता है!",
    ),
}
FALLBACK = {
    "en": "Sorry, I do not know how to do that yet. Say help to hear what I can do.",
    "hi": "माफ़ कीजिए, मुझे यह अभी नहीं आता। मैं क्या कर सकता हूँ, यह सुनने के लिए मदद कहिए।",
}

# Arithmetic: canonical operation -> (function, English word, Hindi word)
_CANON = {
    "add": (operator.add, "plus", "जोड़"),
    "sub": (operator.sub, "minus", "घटा"),
    "mul": (operator.mul, "times", "गुणा"),
    "div": (operator.truediv, "divided by", "भाग"),
}
_ALIASES = {
    "+": "add", "plus": "add", "जोड़": "add", "जमा": "add", "प्लस": "add",
    "-": "sub", "minus": "sub", "घटा": "sub", "माइनस": "sub",
    "*": "mul", "x": "mul", "×": "mul", "times": "mul", "multiplied by": "mul", "गुणा": "mul",
    "/": "div", "÷": "div", "divided by": "div", "over": "div", "भाग": "div", "बटा": "div",
}
_ALIAS_N = {normalize(k): v for k, v in _ALIASES.items()}
_NUM = r"(\d+(?:\.\d+)?)"
_CALC_RE = re.compile(
    _NUM + r"\s*(" + "|".join(re.escape(k) for k in sorted(_ALIAS_N, key=len, reverse=True)) + r")\s*" + _NUM
)


def _fmt(number: float) -> str:
    """8.0 -> '8', 3.3333 -> '3.33'."""
    if float(number).is_integer():
        return str(int(number))
    return f"{number:.2f}".rstrip("0").rstrip(".")


# --------------------------------------------------------------------------- #
# City extraction for the weather command
# --------------------------------------------------------------------------- #
_EN_CITY = re.compile(
    r"\b(?:in|at|for)\s+([a-z]+(?: [a-z]+){0,2}?)(?:\s+(?:today|now|tonight|tomorrow|please|right))*$"
)
_HI_CITY = re.compile(
    r"(?:(नई|new) )?([\u0900-\u097F]+) (?:का|के|की|में|मे) (?:मौसम|तापमान|बारिश)"
)
_HI_NOT_CITY = {"आज", "अभी", "कल", "अब", "यहाँ", "यहां", "बाहर", "आजकल", "कैसा", "कैसे"}


def extract_city(text: str) -> str | None:
    """'weather in new delhi today' -> 'New Delhi';  'मुंबई का मौसम' -> 'मुंबई'."""
    spoken = tokenize(text)
    m = _HI_CITY.search(spoken)
    if m and m.group(2) not in _HI_NOT_CITY:
        return f"{m.group(1)} {m.group(2)}" if m.group(1) else m.group(2)
    m = _EN_CITY.search(spoken)
    if m and not m.group(1).startswith("the "):
        return m.group(1).title()
    return None


# --------------------------------------------------------------------------- #
# Handlers: one small function per command
# --------------------------------------------------------------------------- #
def h_greeting(ctx: Context, text: str, lang: str) -> str:
    return pick(lang, "Hello! How can I help you today?",
                "नमस्ते! मैं आपकी क्या मदद करूँ?")


def h_how_are_you(ctx: Context, text: str, lang: str) -> str:
    return pick(lang, "I am doing great, thank you for asking! How are you?",
                "मैं बिल्कुल ठीक हूँ, पूछने के लिए धन्यवाद! आप कैसे हैं?")


def h_name(ctx: Context, text: str, lang: str) -> str:
    return pick(lang, f"My name is {ctx.name}. I am your voice assistant.",
                f"मेरा नाम {ctx.name} है। मैं आपका वॉइस असिस्टेंट हूँ।")


def h_time(ctx: Context, text: str, lang: str) -> str:
    now = ctx.now()
    h12 = now.hour % 12 or 12
    if lang == "hi":
        period = ("सुबह" if 4 <= now.hour < 12 else "दोपहर" if now.hour < 16
                  else "शाम" if now.hour < 20 else "रात")
        if now.minute == 0:
            return f"अभी {period} के {h12} बजे हैं।"
        return f"अभी {period} के {h12} बजकर {now.minute} मिनट हुए हैं।"
    return f"It is {h12}:{now.minute:02d} {'AM' if now.hour < 12 else 'PM'}."


def h_date(ctx: Context, text: str, lang: str) -> str:
    now = ctx.now()
    day, month = WEEKDAYS[lang][now.weekday()], MONTHS[lang][now.month - 1]
    return pick(lang, f"Today is {day}, {now.day} {month} {now.year}.",
                f"आज {day} है, {now.day} {month} {now.year}।")


def h_weather(ctx: Context, text: str, lang: str) -> str:
    city = extract_city(text) or ctx.city
    try:
        report = ctx.weather_fn(city)
    except weather.CityNotFound:
        return pick(lang, f"Sorry, I could not find a city called {city}.",
                    f"माफ़ कीजिए, मुझे {city} नाम का शहर नहीं मिला।")
    except weather.WeatherError as exc:
        log.warning("weather failed: %s", exc)
        return pick(lang, "Sorry, I could not reach the weather service right now.",
                    "माफ़ कीजिए, अभी मौसम की जानकारी नहीं मिल पा रही है।")
    temp, desc = round(report.temperature_c), weather.describe(report.code, lang)
    return pick(lang, f"In {report.city} it is {temp} degrees Celsius. Conditions are {desc}.",
                f"{report.city} में अभी तापमान {temp} डिग्री सेल्सियस है, {desc}।")


def h_joke(ctx: Context, text: str, lang: str) -> str:
    return ctx.rng.choice(JOKES[lang])


def h_calculate(ctx: Context, text: str, lang: str) -> str:
    m = _CALC_RE.search(normalize(text))
    if not m:
        return pick(lang, "Tell me a sum, like 5 plus 3.", "कोई हिसाब बोलिए, जैसे 5 जोड़ 3।")
    a, b = float(m.group(1)), float(m.group(3))
    func, en_word, hi_word = _CANON[_ALIAS_N[m.group(2)]]
    if func is operator.truediv and b == 0:
        return pick(lang, "I cannot divide by zero.", "शून्य से भाग नहीं दिया जा सकता।")
    fa, fb, fr = _fmt(a), _fmt(b), _fmt(func(a, b))
    return pick(lang, f"{fa} {en_word} {fb} is {fr}.", f"{fa} {hi_word} {fb} बराबर {fr} है।")


def h_flip_coin(ctx: Context, text: str, lang: str) -> str:
    heads = ctx.rng.random() < 0.5
    return pick(lang, f"It is {'heads' if heads else 'tails'}!",
                f"सिक्का गिरा: {'चित' if heads else 'पट'}!")


def h_help(ctx: Context, text: str, lang: str) -> str:
    return pick(
        lang,
        "I can tell you the time, the date and the weather. I can tell jokes, "
        "do simple maths like 5 plus 3, and flip a coin. Say exit to stop.",
        "मैं समय, तारीख और मौसम बता सकता हूँ। चुटकुले सुना सकता हूँ, 5 जोड़ 3 जैसा आसान हिसाब "
        "कर सकता हूँ और सिक्का उछाल सकता हूँ। रुकने के लिए एग्जिट कहिए।",
    )


# --------------------------------------------------------------------------- #
# Intent + registry
# --------------------------------------------------------------------------- #
@dataclass
class Intent:
    name: str
    keywords: tuple[str, ...]
    handler: Handler
    pattern: re.Pattern | None = None            # optional regex bonus (+3)
    _kw: tuple[str, ...] = field(init=False, repr=False, default=())

    def __post_init__(self) -> None:
        self._kw = tuple(tokenize(k) for k in self.keywords)  # same form as user text

    def score(self, spoken: str, raw: str) -> int:
        padded = f" {spoken} "
        total = sum(len(kw.split()) for kw in self._kw if f" {kw} " in padded)
        if self.pattern and self.pattern.search(raw):
            total += 3
        return total


# Order = priority when two intents tie.
DEFAULT_INTENTS: list[Intent] = [
    Intent("time", ("time", "what time", "समय", "टाइम", "बजे", "कितने बजे"), h_time),
    Intent("date", ("date", "what day", "तारीख", "तिथि", "कौन सा दिन"), h_date),
    Intent("weather", ("weather", "temperature", "forecast", "rain", "raining",
                       "मौसम", "तापमान", "बारिश"), h_weather),
    Intent("joke", ("joke", "make me laugh", "चुटकुला", "जोक", "मज़ाक", "हंसाओ", "हँसाओ"), h_joke),
    Intent("calculate", ("calculate", "calculator", "maths", "math", "गणित"), h_calculate,
           pattern=_CALC_RE),
    Intent("flip_coin", ("flip a coin", "toss a coin", "coin", "toss", "heads or tails",
                         "सिक्का", "टॉस", "चित या पट", "चित पट"), h_flip_coin),
    Intent("name", ("your name", "who are you", "what are you called", "तुम्हारा नाम",
                    "आपका नाम", "तेरा नाम", "तुम कौन हो", "आप कौन हैं", "अपना नाम"), h_name),
    Intent("how_are_you", ("how are you", "how do you do", "कैसे हो", "कैसी हो",
                           "आप कैसे हैं", "क्या हाल"), h_how_are_you),
    Intent("help", ("help", "what can you do", "commands", "options", "मदद", "सहायता",
                    "क्या कर सकते"), h_help),
    Intent("greeting", ("hello", "hi", "hey", "good morning", "good afternoon", "good evening",
                        "namaste", "नमस्ते", "नमस्कार", "हेलो", "हैलो", "हाय", "सुप्रभात"), h_greeting),
]


class RuleBasedAgent:
    """Maps a sentence to the best-scoring intent and runs its handler."""

    def __init__(self, ctx: Context | None = None, intents: list[Intent] | None = None) -> None:
        self.ctx = ctx or Context()
        self.intents = list(intents) if intents is not None else list(DEFAULT_INTENTS)

    def match(self, text: str) -> Intent | None:
        spoken, raw = tokenize(text), normalize(text)
        best, best_score = None, 0
        for intent in self.intents:
            score = intent.score(spoken, raw)
            if score > best_score:  # strict '>' => earlier intent wins ties
                best, best_score = intent, score
        return best

    def respond(self, text: str) -> Response:
        lang = detect_language(text)
        intent = self.match(text)
        if intent is None:
            return Response("fallback", FALLBACK[lang], lang)
        try:
            return Response(intent.name, intent.handler(self.ctx, text, lang), lang)
        except Exception:  # a buggy handler must never crash the voice loop
            log.exception("handler '%s' failed", intent.name)
            return Response("error", pick(lang, "Sorry, something went wrong.",
                                          "माफ़ कीजिए, कुछ गड़बड़ हो गई।"), lang)


if __name__ == "__main__":
    agent = RuleBasedAgent()
    for sentence in sys.argv[1:] or ["what time is it"]:
        r = agent.respond(sentence)
        print(f"{sentence!r} -> [{r.intent}] {r.text}")