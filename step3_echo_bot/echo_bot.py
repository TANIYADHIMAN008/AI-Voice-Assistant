#!/usr/bin/env python3
"""
Step 3 - Echo Bot
=================

You speak, the bot repeats it back. Runs in a loop until you say "exit".

    mic --> STT (step 2) --> text --> TTS (step 1) --> speaker --> (repeat)

Code structure
--------------
* ``is_exit_command``  - pure function: does this sentence mean "stop"?
* ``EchoBot``          - the conversation loop. It receives ``listen`` and
                         ``speak`` functions, so it contains no hardware code
                         and can be tested with fakes.
* ``make_listener`` / ``make_speaker`` - wire the real microphone (stt.py)
                         and speaker (tts.py) into those two functions.
* ``main``             - CLI, start-up checks, top-level error handling.

Usage
-----
    python echo_bot.py                 # English
    python echo_bot.py --lang hi       # Hindi
    python echo_bot.py --prefix "You said"   # "You said hello"
    python echo_bot.py --engine gtts   # better voice (needs internet)
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from pathlib import Path
from typing import Callable

# --- Reuse the modules written in steps 1 and 2 ----------------------------- #
_ROOT = Path(__file__).resolve().parents[1]
for _folder in ("step1_tts", "step2_stt"):
    sys.path.insert(0, str(_ROOT / _folder))
try:
    import speech_recognition as sr
    import stt  # step 2: microphone -> text
    import tts  # step 1: text -> speaker
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        f"Could not import a module ({exc}).\n"
        "Keep step1_tts/ and step2_stt/ next to step3_echo_bot/ and run "
        "'pip install -r requirements.txt'."
    )

log = logging.getLogger("echo_bot")

# --------------------------------------------------------------------------- #
# Exit-word detection
# --------------------------------------------------------------------------- #
# Words that mean "stop". Hindi forms are written without the nukta dot (see
# _normalize) so "एक्ज़िट" and "एक्जिट" both match.
EXIT_WORDS = {"exit", "quit", "एग्जिट", "एक्जिट", "बंद"}
MAX_EXIT_PHRASE_WORDS = 3  # "exit", "please exit", "बंद करो" ... but not a long sentence

# Latin letters/digits plus Devanagari, excluding the danda punctuation marks
# (U+0964/U+0965). Python's \w would split Hindi words at vowel signs.
_WORD = re.compile(r"[a-z0-9\u0900-\u0963\u0966-\u097F]+")


def _normalize(text: str) -> str:
    return text.lower().replace("\u093c", "")  # drop the Devanagari nukta


def is_exit_command(text: str) -> bool:
    """True for short utterances containing an exit word.

    Long sentences such as "I want to exit the building" do NOT count, so the
    bot does not quit by accident.
    """
    words = _WORD.findall(_normalize(text))
    return 0 < len(words) <= MAX_EXIT_PHRASE_WORDS and any(w in EXIT_WORDS for w in words)


# --------------------------------------------------------------------------- #
# Spoken messages
# --------------------------------------------------------------------------- #
MESSAGES = {
    "en": {
        "greeting": "Hello! I will repeat whatever you say. Say exit to stop.",
        "sorry": "Sorry, I did not catch that.",
        "goodbye": "Goodbye!",
    },
    "hi": {
        "greeting": "नमस्ते! आप जो कहेंगे मैं दोहराऊँगा। रुकने के लिए एग्जिट कहिए।",
        "sorry": "माफ़ कीजिए, मैं समझ नहीं पाया।",
        "goodbye": "अलविदा!",
    },
}


# --------------------------------------------------------------------------- #
# The bot (hardware-free, so it is easy to test)
# --------------------------------------------------------------------------- #
class EchoBot:
    """Listen -> print -> repeat, until the user says an exit word."""

    def __init__(self, listen: Callable[[], str], speak: Callable[[str], None],
                 lang: str = "en", prefix: str = "", max_errors: int = 5) -> None:
        self.listen = listen          # returns text, or raises an STT exception
        self.speak = speak            # speaks text, may raise tts.TTSError
        self.msg = MESSAGES["hi" if lang.lower().startswith("hi") else "en"]
        self.prefix = prefix.strip()
        self.max_errors = max_errors  # consecutive service failures before giving up

    def say(self, text: str) -> None:
        """Print and speak. A TTS failure is reported but never stops the bot."""
        print(f"Bot: {text}")
        try:
            self.speak(text)
        except tts.TTSError as exc:
            print(f"  [speech error] {exc}")

    def run(self) -> int:
        """Main loop. Returns a process exit code (0 = normal exit)."""
        self.say(self.msg["greeting"])
        service_errors = 0

        while True:
            print("\nListening...")
            try:
                text = self.listen()
            except sr.WaitTimeoutError:
                print("  (silence)")          # nobody spoke: just listen again
                continue
            except sr.UnknownValueError:
                self.say(self.msg["sorry"])     # speech heard but not understood
                continue
            except stt.STTError as exc:         # no internet / mic problem
                service_errors += 1
                print(f"  [error {service_errors}/{self.max_errors}] {exc}")
                if service_errors >= self.max_errors:
                    print("Too many consecutive errors - shutting down.")
                    return 1
                continue

            service_errors = 0                  # a good turn resets the counter
            print(f"You: {text}")

            if is_exit_command(text):
                self.say(self.msg["goodbye"])
                return 0

            self.say(f"{self.prefix} {text}".strip())  # the actual echo


# --------------------------------------------------------------------------- #
# Real hardware wiring
# --------------------------------------------------------------------------- #
def open_microphone(device: int | None) -> sr.Microphone:
    try:
        return sr.Microphone(device_index=device)
    except (AttributeError, OSError) as exc:
        raise stt.STTError(
            f"Microphone unavailable: {exc}\n"
            "  Is PyAudio installed and a mic connected? Try: python ../step2_stt/stt.py --list-mics"
        ) from exc


def make_listener(mic: sr.Microphone, recognizer: sr.Recognizer, language: str,
                  timeout: float, phrase_limit: float) -> Callable[[], str]:
    """Return listen() -> text. The mic is opened only while listening, so the
    bot never records (and re-transcribes) its own voice."""
    def listen() -> str:
        with mic as source:
            audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
        return stt.transcribe(recognizer, audio, language).text
    return listen


def make_speaker(engine: str, rate: int) -> Callable[[str], None]:
    """Return speak(text). Language is auto-detected per sentence (Hindi/English)."""
    def speak(text: str) -> None:
        tts.speak(text, lang="auto", engine=engine, rate=rate)
    return speak


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Echo bot: speak, and it repeats you.")
    p.add_argument("--lang", default="en", help="Speech language: en (default), hi, or e.g. en-US.")
    p.add_argument("--prefix", default="", help='Words spoken before the echo, e.g. "You said".')
    p.add_argument("--engine", choices=("auto", "pyttsx3", "gtts"), default="auto",
                   help="TTS engine (default: offline voice if available, else gTTS).")
    p.add_argument("--rate", type=int, default=160, help="pyttsx3 speaking speed (words/min).")
    p.add_argument("--device", type=int, default=None, help="Microphone index.")
    p.add_argument("--calibrate", type=float, default=1.0, help="Seconds of noise calibration.")
    p.add_argument("--fixed-threshold", type=int, default=None, metavar="N")
    p.add_argument("--pause", type=float, default=0.8, help="Silence (s) that ends a phrase.")
    p.add_argument("--timeout", type=float, default=10, help="Wait this long for speech to start.")
    p.add_argument("--phrase-limit", type=float, default=15, help="Max phrase length (s).")
    p.add_argument("--max-errors", type=int, default=5,
                   help="Quit after this many consecutive service errors.")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING,
                        format="%(levelname)s: %(message)s")
    if not args.verbose:  # tts logs a fallback warning on every sentence otherwise
        logging.getLogger("tts").setLevel(logging.ERROR)

    language = stt.resolve_language(args.lang)
    recognizer = stt.make_recognizer(args.fixed_threshold, args.pause)

    try:
        mic = open_microphone(args.device)
        with mic as source:
            print(f"Calibrating for background noise ({args.calibrate}s) - stay quiet...")
            recognizer.adjust_for_ambient_noise(source, duration=args.calibrate)
        print(f"Ready ({language}). Say 'exit' or press Ctrl+C to stop.")

        bot = EchoBot(
            listen=make_listener(mic, recognizer, language, args.timeout, args.phrase_limit),
            speak=make_speaker(args.engine, args.rate),
            lang=args.lang, prefix=args.prefix, max_errors=args.max_errors,
        )
        return bot.run()
    except stt.STTError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nBye!")
        return 0


if __name__ == "__main__":
    sys.exit(main())