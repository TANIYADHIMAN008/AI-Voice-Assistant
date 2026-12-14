#!/usr/bin/env python3
"""
Step 1 - Text-to-Speech (TTS)
=============================

Takes text (from the command line, an interactive prompt, or a demo) and
speaks it out loud in English or Hindi.

Two engines are supported behind one small interface:

* ``pyttsx3`` - OFFLINE. Talks to the voices already installed in your OS
  (SAPI5 on Windows, NSSpeechSynthesizer on macOS, eSpeak on Linux).
* ``gtts``    - ONLINE. Sends the text to Google's TTS service, which returns
  an MP3 that we play with ``pygame``.

Usage examples
--------------
    python tts.py "Hello, how are you?"
    python tts.py "नमस्ते, आप कैसे हैं?"            # language auto-detected
    python tts.py --engine gtts --lang hi "धन्यवाद"
    python tts.py --save hello.mp3 --engine gtts "Save me to a file"
    python tts.py --demo                              # English + Hindi sample
    python tts.py --list-voices                       # voices pyttsx3 can see
    python tts.py                                     # interactive mode
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import tempfile
from abc import ABC, abstractmethod
from pathlib import Path

# Silence pygame's banner before it is imported anywhere.
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

log = logging.getLogger("tts")

SUPPORTED_LANGS = ("en", "hi")

# Any character in the Devanagari Unicode block means "this is Hindi".
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")

DEMO_TEXTS = {
    "en": "Hello! I am your voice assistant. This is a text to speech test.",
    "hi": "नमस्ते! मैं आपका वॉइस असिस्टेंट हूँ। यह टेक्स्ट टू स्पीच का परीक्षण है।",
}


class TTSError(RuntimeError):
    """Raised for any expected, user-fixable TTS failure."""


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def detect_language(text: str) -> str:
    """Return 'hi' if the text contains Devanagari characters, else 'en'."""
    return "hi" if _DEVANAGARI.search(text) else "en"


def play_audio_file(path: Path) -> None:
    """Play an audio file (mp3/wav/ogg) through the default speaker, blocking."""
    try:
        import pygame
    except ImportError as exc:  # pragma: no cover
        raise TTSError("pygame is required for playback: pip install pygame") from exc

    try:
        pygame.mixer.init()
    except pygame.error as exc:
        raise TTSError(f"No audio output device available: {exc}") from exc

    try:
        pygame.mixer.music.load(str(path))
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            pygame.time.wait(100)
    finally:
        # unload() releases the file handle (needed on Windows before the
        # temp file is deleted).
        pygame.mixer.music.unload()
        pygame.mixer.quit()


# --------------------------------------------------------------------------- #
# Engine interface
# --------------------------------------------------------------------------- #
class TTSEngine(ABC):
    """Common interface so the rest of the project can swap engines freely."""

    name: str

    @abstractmethod
    def speak(self, text: str, lang: str) -> None:
        """Synthesize `text` and play it out loud."""

    @abstractmethod
    def save(self, text: str, lang: str, path: Path) -> None:
        """Synthesize `text` and write the audio to `path`."""


# --------------------------------------------------------------------------- #
# Engine 1: pyttsx3 (offline)
# --------------------------------------------------------------------------- #
class Pyttsx3Engine(TTSEngine):
    """Offline TTS using the operating system's installed voices."""

    name = "pyttsx3"

    # Voice names that identify Hindi / English on common platforms when the
    # voice does not expose a clean language code.
    _NAME_HINTS = {
        "hi": ("hindi", "hi-in", "hi_in", "kalpana", "hemant", "lekha"),
        "en": ("english", "en-us", "en_us", "en-gb", "en_gb", "zira", "david", "samantha"),
    }

    def __init__(self, rate: int = 160, volume: float = 1.0) -> None:
        try:
            import pyttsx3  # noqa: F401  (imported lazily so gtts-only users don't need it)
        except ImportError as exc:
            raise TTSError("pyttsx3 is not installed: pip install pyttsx3") from exc
        self.rate = rate
        self.volume = volume

    # -- voice selection ---------------------------------------------------- #
    @staticmethod
    def _voice_codes(voice) -> list[str]:
        """Primary language subtags a voice advertises, e.g. ['hi'] or ['en']."""
        codes = []
        for raw in voice.languages or []:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", "ignore")
            code = re.sub(r"[^A-Za-z_-]", "", str(raw)).lower()
            if code:
                codes.append(re.split(r"[-_]", code)[0])
        return codes

    @classmethod
    def _find_voice(cls, engine, lang: str):
        voices = engine.getProperty("voices")
        # Pass 1: trust the language codes the voices advertise.
        for voice in voices:
            if lang in cls._voice_codes(voice):
                return voice
        # Pass 2: some drivers (e.g. Windows SAPI5) expose no codes, so look
        # for hints in the id / name. Skip voices that DO advertise a
        # different language (avoids "Chinese ... latin as English").
        for voice in voices:
            if cls._voice_codes(voice):
                continue
            haystack = f"{voice.id} {voice.name}".lower()
            if any(hint in haystack for hint in cls._NAME_HINTS[lang]):
                return voice
        return None

    def supports(self, lang: str) -> bool:
        """True if an installed voice for `lang` exists."""
        import pyttsx3

        try:
            engine = pyttsx3.init()
            found = self._find_voice(engine, lang) is not None
            engine.stop()
            return found
        except Exception as exc:  # driver problems => treat as unsupported
            log.debug("pyttsx3 probe failed: %s", exc)
            return False

    def _configured_engine(self, lang: str):
        """Create a fresh engine configured for `lang`.

        A new engine per call avoids a known pyttsx3 bug where
        ``runAndWait()`` hangs or goes silent on the 2nd call on some OSes.
        """
        import pyttsx3

        try:
            engine = pyttsx3.init()
        except Exception as exc:
            raise TTSError(f"Could not start the pyttsx3 driver: {exc}") from exc

        voice = self._find_voice(engine, lang)
        if voice is None:
            raise TTSError(
                f"No installed '{lang}' voice found for pyttsx3. "
                "Install a language pack (Windows: Settings > Time & Language > "
                "Speech; Linux: sudo apt install espeak-ng) or use --engine gtts."
            )
        log.info("pyttsx3 voice: %s", voice.name)
        engine.setProperty("voice", voice.id)
        engine.setProperty("rate", self.rate)
        engine.setProperty("volume", self.volume)
        return engine

    # -- public API --------------------------------------------------------- #
    def speak(self, text: str, lang: str) -> None:
        engine = self._configured_engine(lang)
        engine.say(text)
        engine.runAndWait()
        engine.stop()

    def save(self, text: str, lang: str, path: Path) -> None:
        engine = self._configured_engine(lang)
        engine.save_to_file(text, str(path))
        engine.runAndWait()
        engine.stop()

    @staticmethod
    def list_voices() -> list[tuple[str, str, str]]:
        import pyttsx3

        engine = pyttsx3.init()
        rows = []
        for v in engine.getProperty("voices"):
            langs = ",".join(
                (l.decode("utf-8", "ignore") if isinstance(l, bytes) else str(l)).strip("\x05")
                for l in (v.languages or [])
            )
            rows.append((v.name, langs, v.id))
        engine.stop()
        return rows


# --------------------------------------------------------------------------- #
# Engine 2: gTTS (online)
# --------------------------------------------------------------------------- #
class GTTSEngine(TTSEngine):
    """Online TTS: Google returns an MP3, which we play with pygame."""

    name = "gtts"

    def __init__(self, slow: bool = False) -> None:
        try:
            import gtts  # noqa: F401
        except ImportError as exc:
            raise TTSError("gTTS is not installed: pip install gTTS") from exc
        self.slow = slow

    def save(self, text: str, lang: str, path: Path) -> None:
        from gtts import gTTS
        from gtts.tts import gTTSError

        try:
            gTTS(text=text, lang=lang, slow=self.slow).save(str(path))
        except gTTSError as exc:
            path.unlink(missing_ok=True)  # gTTS leaves an empty file on failure
            raise TTSError(f"gTTS request failed (are you online?): {exc}") from exc
        except Exception as exc:  # requests/connection errors
            path.unlink(missing_ok=True)
            raise TTSError(f"gTTS failed: {exc}") from exc

    def speak(self, text: str, lang: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mp3 = Path(tmp) / "speech.mp3"
            self.save(text, lang, mp3)
            play_audio_file(mp3)


# --------------------------------------------------------------------------- #
# Engine factory
# --------------------------------------------------------------------------- #
def get_engine(name: str, lang: str, rate: int, slow: bool) -> TTSEngine:
    """Build the requested engine. 'auto' = offline when possible, else gTTS."""
    if name == "pyttsx3":
        return Pyttsx3Engine(rate=rate)
    if name == "gtts":
        return GTTSEngine(slow=slow)

    # auto
    try:
        offline = Pyttsx3Engine(rate=rate)
        if offline.supports(lang):
            return offline
        log.warning("No offline '%s' voice found - falling back to gTTS (needs internet).", lang)
    except TTSError as exc:
        log.warning("%s - falling back to gTTS.", exc)
    return GTTSEngine(slow=slow)


# --------------------------------------------------------------------------- #
# High-level function used by the CLI (and by later steps of the project)
# --------------------------------------------------------------------------- #
def speak(text: str, lang: str = "auto", engine: str = "auto",
          rate: int = 160, slow: bool = False, save_to: Path | None = None) -> None:
    """Speak (and optionally save) `text`. Reusable from other modules."""
    text = text.strip()
    if not text:
        raise TTSError("Nothing to say: the text is empty.")
    if lang == "auto":
        lang = detect_language(text)
    if lang not in SUPPORTED_LANGS:
        raise TTSError(f"Unsupported language '{lang}'. Choose from {SUPPORTED_LANGS}.")

    tts = get_engine(engine, lang, rate, slow)
    log.info("Engine=%s  lang=%s  chars=%d", tts.name, lang, len(text))

    if save_to is not None:
        tts.save(text, lang, save_to)
        log.info("Saved audio to %s", save_to)
    else:
        tts.speak(text, lang)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Speak text out loud (English / Hindi).")
    p.add_argument("text", nargs="*", help="Text to speak. Omit for interactive mode.")
    p.add_argument("--lang", choices=("auto", *SUPPORTED_LANGS), default="auto",
                   help="Language (default: auto-detect from the script used).")
    p.add_argument("--engine", choices=("auto", "pyttsx3", "gtts"), default="auto",
                   help="auto = pyttsx3 if a voice exists, else gTTS.")
    p.add_argument("--rate", type=int, default=160, help="pyttsx3 words/minute.")
    p.add_argument("--slow", action="store_true", help="gTTS: slower speech.")
    p.add_argument("--save", type=Path, metavar="FILE",
                   help="Write audio to FILE instead of playing it.")
    p.add_argument("--demo", action="store_true", help="Speak an English and a Hindi sample.")
    p.add_argument("--list-voices", action="store_true", help="List pyttsx3 voices and exit.")
    p.add_argument("-v", "--verbose", action="store_true", help="Debug logging.")
    return p


def interactive(args: argparse.Namespace) -> None:
    print("Type text and press Enter to hear it. Empty line or 'quit' exits.")
    while True:
        try:
            line = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not line or line.lower() in {"quit", "exit"}:
            return
        try:
            speak(line, args.lang, args.engine, args.rate, args.slow)
        except TTSError as exc:
            print(f"[error] {exc}")  # keep the loop alive after a failure


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s: %(message)s")

    try:
        if args.list_voices:
            for name, langs, vid in Pyttsx3Engine.list_voices():
                print(f"{name:30} langs=[{langs}]  id={vid}")
        elif args.demo:
            for lang, text in DEMO_TEXTS.items():
                print(f"[{lang}] {text}")
                speak(text, lang, args.engine, args.rate, args.slow, args.save and
                      args.save.with_stem(f"{args.save.stem}_{lang}"))
        elif args.text:
            speak(" ".join(args.text), args.lang, args.engine, args.rate, args.slow, args.save)
        else:
            interactive(args)
    except TTSError as exc:
        log.error("%s", exc)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
