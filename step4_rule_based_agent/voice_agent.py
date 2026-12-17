#!/usr/bin/env python3
"""
Step 4 - Rule-Based Voice Agent
===============================

    mic --> STT --> RuleBasedAgent (intents.py) --> TTS --> speaker

This file only handles audio and the conversation loop. All the "thinking"
lives in intents.py, which knows nothing about microphones or speakers.

Usage
-----
    python voice_agent.py                    # English voice agent
    python voice_agent.py --lang hi          # listen for Hindi
    python voice_agent.py --city Mumbai      # default city for "weather"
    python voice_agent.py --text             # type commands instead of speaking
    python voice_agent.py --text --mute      # type commands, no audio at all
Say "exit" (or press Ctrl+C) to stop.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Callable

# Reuse the audio helpers from step 3 (which in turn puts steps 1 and 2 on the path).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "step3_echo_bot"))
try:
    import speech_recognition as sr
    import echo_bot
    from echo_bot import is_exit_command, make_listener, make_speaker, open_microphone, stt, tts
    import intents
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        f"Could not import a module ({exc}).\n"
        "Keep step1_tts/, step2_stt/, step3_echo_bot/ and step4_rule_agent/ side by side "
        "and run 'pip install -r requirements.txt'."
    )

log = logging.getLogger("voice_agent")


class VoiceAgent:
    """Listen -> understand (rules) -> answer, until the user says exit."""

    def __init__(self, listen: Callable[[], str], speak: Callable[[str], None],
                 agent: intents.RuleBasedAgent, lang: str = "en",
                 max_errors: int = 5, text_mode: bool = False) -> None:
        self.listen = listen
        self.speak = speak
        self.agent = agent
        self.lang = "hi" if lang.lower().startswith("hi") else "en"
        self.msg = echo_bot.MESSAGES[self.lang]   # sorry / goodbye texts from step 3
        self.max_errors = max_errors
        self.text_mode = text_mode                # typed input: no "Listening..." banner

    def greeting(self) -> str:
        name = self.agent.ctx.name
        return intents.pick(
            self.lang,
            f"Hello! I am {name}, your voice assistant. Ask me the time, the weather or a joke. "
            "Say help to hear everything I can do, or exit to stop.",
            f"नमस्ते! मैं {name} हूँ, आपका वॉइस असिस्टेंट। मुझसे समय, मौसम या चुटकुला पूछिए। "
            "सब कुछ सुनने के लिए मदद कहिए, रुकने के लिए एग्जिट।",
        )

    def say(self, text: str) -> None:
        """Print and speak. A TTS failure is reported but never stops the agent."""
        print(f"Bot: {text}")
        try:
            self.speak(text)
        except tts.TTSError as exc:
            print(f"  [speech error] {exc}")

    def run(self) -> int:
        """Main loop. Returns a process exit code (0 = normal exit)."""
        self.say(self.greeting())
        service_errors = 0

        while True:
            if not self.text_mode:
                print("\nListening...")
            try:
                text = self.listen()
            except EOFError:                      # typed input ended (Ctrl+D / piped file)
                print()
                return 0
            except sr.WaitTimeoutError:
                print("  (silence)")
                continue
            except sr.UnknownValueError:
                self.say(self.msg["sorry"])
                continue
            except stt.STTError as exc:
                service_errors += 1
                print(f"  [error {service_errors}/{self.max_errors}] {exc}")
                if service_errors >= self.max_errors:
                    print("Too many consecutive errors - shutting down.")
                    return 1
                continue

            service_errors = 0
            if not text.strip():
                continue
            if not self.text_mode:
                print(f"You: {text}")

            if is_exit_command(text):
                self.say(self.msg["goodbye"])
                return 0

            response = self.agent.respond(text)
            print(f"  [intent: {response.intent}]")
            self.say(response.text)


def text_listen() -> str:
    """Typed input instead of the microphone (handy for testing)."""
    return input("You: ")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Rule-based voice agent (English / Hindi).")
    p.add_argument("--lang", default="en", help="Language to listen for: en (default), hi, or e.g. en-US.")
    p.add_argument("--name", default="Mitra", help="The agent's name.")
    p.add_argument("--city", default="Delhi", help="Default city for weather questions.")
    p.add_argument("--text", action="store_true", help="Type commands instead of using the microphone.")
    p.add_argument("--mute", action="store_true", help="Do not speak replies (print only).")
    p.add_argument("--engine", choices=("auto", "pyttsx3", "gtts"), default="auto", help="TTS engine.")
    p.add_argument("--rate", type=int, default=160, help="pyttsx3 speaking speed.")
    p.add_argument("--device", type=int, default=None, help="Microphone index.")
    p.add_argument("--calibrate", type=float, default=1.0, help="Seconds of noise calibration.")
    p.add_argument("--fixed-threshold", type=int, default=None, metavar="N")
    p.add_argument("--pause", type=float, default=0.8, help="Silence (s) that ends a phrase.")
    p.add_argument("--timeout", type=float, default=10, help="Wait this long for speech to start.")
    p.add_argument("--phrase-limit", type=float, default=15, help="Max phrase length (s).")
    p.add_argument("--max-errors", type=int, default=5, help="Quit after N consecutive service errors.")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    # Windows consoles often default to a legacy code page that turns Hindi into '?'.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING,
                        format="%(levelname)s: %(message)s")
    if not args.verbose:  # keep the console clean for the user (errors are still spoken)
        for noisy in ("tts", "intents"):
            logging.getLogger(noisy).setLevel(logging.ERROR)

    agent = intents.RuleBasedAgent(intents.Context(name=args.name, city=args.city))
    speak = (lambda text: None) if args.mute else make_speaker(args.engine, args.rate)

    try:
        if args.text:
            listen = text_listen
        else:
            language = stt.resolve_language(args.lang)
            recognizer = stt.make_recognizer(args.fixed_threshold, args.pause)
            mic = open_microphone(args.device)
            with mic as source:
                print(f"Calibrating for background noise ({args.calibrate}s) - stay quiet...")
                recognizer.adjust_for_ambient_noise(source, duration=args.calibrate)
            print(f"Ready ({language}). Say 'exit' or press Ctrl+C to stop.")
            listen = make_listener(mic, recognizer, language, args.timeout, args.phrase_limit)

        bot = VoiceAgent(listen, speak, agent, lang=args.lang,
                         max_errors=args.max_errors, text_mode=args.text)
        return bot.run()
    except stt.STTError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nBye!")
        return 0


if __name__ == "__main__":
    sys.exit(main())