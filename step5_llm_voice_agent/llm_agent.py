#!/usr/bin/env python3
"""
Step 5 - LLM-Powered Voice Agent
================================

    Mic -> STT -> LLM -> TTS -> Speaker

* STT      : Google Web Speech via SpeechRecognition (step 2)
* LLM      : Claude (default) or OpenAI, see llm.py
* TTS      : pyttsx3 / gTTS (step 1)
* Memory   : the last N messages are sent with every request
* Latency  : measured for every turn, from the END OF SPEECH to the moment the
             reply STARTS playing, and split into four parts:

      wait (silence needed to decide you finished) + STT + LLM + TTS

Usage
-----
    python llm_agent.py                       # speak English
    python llm_agent.py --lang hi             # speak Hindi
    python llm_agent.py --provider openai     # use OpenAI instead of Claude
    python llm_agent.py --history 20          # remember the last 20 messages
    python llm_agent.py --log chat.csv        # save every turn + timings to CSV
    python llm_agent.py --text                # type instead of speaking (no mic)
Say "exit" (or press Ctrl+C) to stop. The API key comes from the .env file.
"""

from __future__ import annotations

import argparse
import logging
import statistics
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

# Reuse the audio code from steps 1-3 (step 3 puts steps 1 and 2 on the path).
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "step3_echo_bot"))
try:
    import speech_recognition as sr
    import echo_bot
    from echo_bot import _WORD, _normalize, is_exit_command, open_microphone, stt, tts
    import llm
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        f"Could not import a module ({exc}).\n"
        "Keep step1_tts/, step2_stt/, step3_echo_bot/ and step5_llm_agent/ side by side "
        "and run 'pip install -r requirements.txt'."
    )

log = logging.getLogger("llm_agent")

GREETING = {
    "en": "Hello! I am {name}, your voice assistant. Ask me anything. Say exit to stop.",
    "hi": "नमस्ते! मैं {name} हूँ, आपका वॉइस असिस्टेंट। मुझसे कुछ भी पूछिए। रुकने के लिए एग्जिट कहिए।",
}
LLM_TROUBLE = {
    "en": "Sorry, I am having trouble thinking right now. Please try again.",
    "hi": "माफ़ कीजिए, अभी मुझे जवाब सोचने में दिक्कत हो रही है। कृपया दोबारा कोशिश कीजिए।",
}


# --------------------------------------------------------------------------- #
# Data passed around
# --------------------------------------------------------------------------- #
@dataclass
class Heard:
    """What the listener produced, with timestamps (time.perf_counter seconds)."""
    text: str
    endpoint_s: float = 0.0   # silence the recogniser waited for before deciding you were done
    speech_end: float = 0.0   # moment the recording came back
    stt_done: float = 0.0     # moment the transcript was ready


@dataclass
class Timing:
    """Where the time went in one turn (seconds)."""
    endpoint: float
    stt: float
    llm: float
    tts: float

    @property
    def total(self) -> float:
        """End of speech -> reply starts playing."""
        return self.endpoint + self.stt + self.llm + self.tts


def wants_to_exit(text: str) -> bool:
    """Step 3's rule (short phrase with an exit word) PLUS: a sentence that
    STARTS with exit/quit, e.g. "exit you can leave". (The improvement noted
    in the step 3 report.) A long sentence that merely contains 'exit' does not count."""
    if is_exit_command(text):
        return True
    words = _WORD.findall(_normalize(text))
    return bool(words) and words[0] in echo_bot.EXIT_WORDS


# --------------------------------------------------------------------------- #
# The agent loop (hardware-free: listen / speak / llm are injected)
# --------------------------------------------------------------------------- #
class LLMVoiceAgent:
    def __init__(self, listen: Callable[[], Heard],
                 speak: Callable[[str, Callable[[], None]], None],
                 client: llm.LLMClient, conversation: llm.Conversation,
                 system_prompt: Callable[[], str], lang: str = "en",
                 name: str = "Mitra", max_errors: int = 5, text_mode: bool = False,
                 log_path: Path | None = None,
                 clock: Callable[[], float] = time.perf_counter) -> None:
        self.listen, self.speak = listen, speak
        self.client, self.conversation, self.system_prompt = client, conversation, system_prompt
        self.lang = "hi" if lang.lower().startswith("hi") else "en"
        self.name, self.max_errors, self.text_mode = name, max_errors, text_mode
        self.log_path, self.clock = log_path, clock
        self.timings: list[Timing] = []
        self.turn = 0

    # -- output --------------------------------------------------------------
    def say(self, text: str) -> None:
        """Speak a fixed message (greeting, apology). Not timed."""
        print(f"Bot: {text}")
        try:
            self.speak(text, lambda: None)
        except tts.TTSError as exc:
            print(f"  [speech error] {exc}")

    # -- one question -> answer ---------------------------------------------
    def answer(self, heard: Heard) -> None:
        text = heard.text.strip()
        reply = self.client.reply(self.conversation.messages_for(text), self.system_prompt())
        llm_done = self.clock()                       # the model finished
        self.conversation.add_exchange(text, reply)   # remember it (only after success)
        print(f"Bot: {reply}")

        started: list[float] = []
        try:
            self.speak(reply, lambda: started.append(self.clock()))  # called when audio starts
        except tts.TTSError as exc:
            print(f"  [speech error] {exc}")
        if not started:
            return                                    # nothing was played: no latency to report

        timing = Timing(endpoint=heard.endpoint_s,
                        stt=heard.stt_done - heard.speech_end,
                        llm=llm_done - heard.stt_done,
                        tts=started[0] - llm_done)
        self.timings.append(timing)
        self.turn += 1
        print(f"  [latency] wait {timing.endpoint:.2f}s + STT {timing.stt:.2f}s + LLM {timing.llm:.2f}s"
              f" + TTS {timing.tts:.2f}s = {timing.total:.2f}s  (end of speech -> reply starts)")
        if self.log_path:
            stt.append_csv(self.log_path, {
                "turn": self.turn, "user": text, "reply": reply,
                "wait_s": round(timing.endpoint, 3), "stt_s": round(timing.stt, 3),
                "llm_s": round(timing.llm, 3), "tts_s": round(timing.tts, 3),
                "total_s": round(timing.total, 3)})

    # -- summary ---------------------------------------------------------------
    def print_summary(self) -> None:
        if not self.timings:
            return
        totals = [t.total for t in self.timings]
        mean = lambda xs: sum(xs) / len(xs)
        print(f"\nLatency over {len(totals)} turn(s), end of speech -> reply starts:")
        print(f"  total  mean {mean(totals):.2f}s | median {statistics.median(totals):.2f}s"
              f" | min {min(totals):.2f}s | max {max(totals):.2f}s")
        print(f"  parts  wait {mean([t.endpoint for t in self.timings]):.2f}s"
              f" | STT {mean([t.stt for t in self.timings]):.2f}s"
              f" | LLM {mean([t.llm for t in self.timings]):.2f}s"
              f" | TTS {mean([t.tts for t in self.timings]):.2f}s  (averages)")

    # -- main loop --------------------------------------------------------------
    def run(self) -> int:
        """Returns a process exit code (0 = normal exit)."""
        self.say(GREETING[self.lang].format(name=self.name))
        stt_errors = llm_errors = 0
        try:
            while True:
                if not self.text_mode:
                    print("\nListening...")
                try:
                    heard = self.listen()
                except EOFError:                       # typed input ended
                    print()
                    return 0
                except sr.WaitTimeoutError:
                    print("  (silence)")
                    continue
                except sr.UnknownValueError:
                    self.say(echo_bot.MESSAGES[self.lang]["sorry"])
                    continue
                except stt.STTError as exc:
                    stt_errors += 1
                    print(f"  [error {stt_errors}/{self.max_errors}] {exc}")
                    if stt_errors >= self.max_errors:
                        print("Too many consecutive speech-recognition errors - shutting down.")
                        return 1
                    continue
                stt_errors = 0

                if not heard.text.strip():
                    continue
                if not self.text_mode:
                    print(f"You: {heard.text}")
                if wants_to_exit(heard.text):
                    self.say(echo_bot.MESSAGES[self.lang]["goodbye"])
                    return 0

                try:
                    self.answer(heard)
                    llm_errors = 0
                except llm.LLMError as exc:
                    print(f"  [LLM error] {exc}")
                    if exc.fatal:
                        return 1
                    llm_errors += 1
                    if llm_errors >= self.max_errors:
                        print("Too many consecutive LLM errors - shutting down.")
                        return 1
                    self.say(LLM_TROUBLE[self.lang])
        finally:
            self.print_summary()


# --------------------------------------------------------------------------- #
# Real hardware wiring
# --------------------------------------------------------------------------- #
def make_mic_listener(mic, recognizer: sr.Recognizer, language: str,
                      timeout: float, phrase_limit: float) -> Callable[[], Heard]:
    """Record one phrase, then transcribe it, timestamping both steps."""
    def listen() -> Heard:
        with mic as source:  # opened per turn so the bot never hears its own voice
            audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
        speech_end = time.perf_counter()
        text = stt.transcribe(recognizer, audio, language).text
        return Heard(text, recognizer.pause_threshold, speech_end, time.perf_counter())
    return listen


def make_text_listener() -> Callable[[], Heard]:
    """Typed input (for testing without a microphone): STT time is zero."""
    def listen() -> Heard:
        text = input("You: ")
        now = time.perf_counter()
        return Heard(text, 0.0, now, now)
    return listen


def make_timed_speaker(engine_name: str, rate: int, mute: bool = False
                       ) -> Callable[[str, Callable[[], None]], None]:
    """speak(text, on_start): calls on_start() right before the sound begins.

    gTTS: the MP3 is generated first (that wait counts as TTS time), then
    on_start() fires, then playback begins.  pyttsx3 streams from the OS
    voice, so on_start() fires just before it starts talking."""
    engines: dict[str, tts.TTSEngine] = {}

    def speak(text: str, on_start: Callable[[], None]) -> None:
        if mute:
            on_start()
            return
        lang = tts.detect_language(text)
        if lang not in engines:
            engines[lang] = tts.get_engine(engine_name, lang, rate, False)
        engine = engines[lang]
        if isinstance(engine, tts.GTTSEngine):
            with tempfile.TemporaryDirectory() as tmp:
                mp3 = Path(tmp) / "reply.mp3"
                engine.save(text, lang, mp3)
                on_start()
                tts.play_audio_file(mp3)
        else:
            on_start()
            engine.speak(text, lang)
    return speak


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="LLM-powered voice agent (English / Hindi).")
    p.add_argument("--lang", default="en", help="Language you speak: en (default), hi, or e.g. en-US.")
    p.add_argument("--provider", choices=tuple(llm.DEFAULT_MODELS), default=None,
                   help="LLM provider (default: LLM_PROVIDER from .env, else anthropic).")
    p.add_argument("--model", default=None, help="Model name (default: LLM_MODEL from .env, else a fast model).")
    p.add_argument("--history", type=int, default=10, metavar="N",
                   help="Remember the last N messages (default 10 = 5 question/answer pairs).")
    p.add_argument("--max-tokens", type=int, default=150, help="Maximum length of each reply.")
    p.add_argument("--name", default="Mitra", help="The assistant's name.")
    p.add_argument("--prompt-file", type=Path, help="Use your own system prompt (text file; {name} and {now} allowed).")
    p.add_argument("--log", type=Path, metavar="CSV", help="Save every turn and its timings to a CSV file.")
    p.add_argument("--text", action="store_true", help="Type instead of speaking (no microphone).")
    p.add_argument("--mute", action="store_true", help="Do not speak replies (print only).")
    p.add_argument("--engine", choices=("auto", "pyttsx3", "gtts"), default="auto", help="TTS engine.")
    p.add_argument("--rate", type=int, default=160, help="pyttsx3 speaking speed.")
    p.add_argument("--device", type=int, default=None, help="Microphone index.")
    p.add_argument("--calibrate", type=float, default=1.0, help="Seconds of noise calibration.")
    p.add_argument("--fixed-threshold", type=int, default=None, metavar="N")
    p.add_argument("--pause", type=float, default=0.8, help="Silence (s) that ends a phrase.")
    p.add_argument("--timeout", type=float, default=10, help="Wait this long for speech to start.")
    p.add_argument("--phrase-limit", type=float, default=15, help="Max phrase length (s).")
    p.add_argument("--max-errors", type=int, default=5, help="Quit after N consecutive errors.")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles: avoid '?' for Hindi
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING,
                        format="%(levelname)s: %(message)s")
    if not args.verbose:
        logging.getLogger("tts").setLevel(logging.ERROR)

    try:
        llm.load_env()                                   # reads the .env file
        settings = llm.load_settings(args.provider, args.model)   # fails fast if the key is missing
        client = llm.make_client(settings, max_tokens=args.max_tokens)
        template = (args.prompt_file.read_text(encoding="utf-8") if args.prompt_file
                    else llm.DEFAULT_SYSTEM_PROMPT)
        print(f"LLM: {settings.provider} / {settings.model}   memory: last {args.history} messages")

        if args.text:
            listen = make_text_listener()
        else:
            language = stt.resolve_language(args.lang)
            recognizer = stt.make_recognizer(args.fixed_threshold, args.pause)
            mic = open_microphone(args.device)
            with mic as source:
                print(f"Calibrating for background noise ({args.calibrate}s) - stay quiet...")
                recognizer.adjust_for_ambient_noise(source, duration=args.calibrate)
            print(f"Ready ({language}). Say 'exit' or press Ctrl+C to stop.")
            listen = make_mic_listener(mic, recognizer, language, args.timeout, args.phrase_limit)

        agent = LLMVoiceAgent(
            listen=listen,
            speak=make_timed_speaker(args.engine, args.rate, args.mute),
            client=client,
            conversation=llm.Conversation(args.history),
            system_prompt=lambda: llm.build_system_prompt(template, args.name, datetime.now()),
            lang=args.lang, name=args.name, max_errors=args.max_errors,
            text_mode=args.text, log_path=args.log)
        return agent.run()
    except (llm.LLMError, stt.STTError) as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1
    except OSError as exc:                                # e.g. unreadable --prompt-file
        print(f"[error] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nBye!")
        return 0


if __name__ == "__main__":
    sys.exit(main())