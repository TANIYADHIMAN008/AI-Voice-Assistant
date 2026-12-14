#!/usr/bin/env python3
"""
Step 2 - Speech-to-Text (STT)
=============================

Captures audio from the microphone and prints what you said in the terminal.
Works for English and Hindi.

Pipeline
--------
    microphone --(PyAudio)--> raw audio --(SpeechRecognition)--> Google Web
    Speech API --> text (+ confidence)

Usage examples
--------------
    python stt.py                      # English, keeps listening (Ctrl+C quits)
    python stt.py --lang hi            # Hindi
    python stt.py --once               # one phrase, then exit
    python stt.py --list-mics          # show microphones and their index
    python stt.py --device 2           # use microphone #2
    python stt.py --file speech.wav    # transcribe a WAV file (good for noise tests)
    python stt.py --log results.csv    # append every result to a CSV for analysis
"""

from __future__ import annotations

import argparse
import csv
import logging
import math
import sys
import time
from array import array
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import speech_recognition as sr

log = logging.getLogger("stt")

# Short names -> BCP-47 codes understood by the Google recognizer.
# "-IN" variants are tuned for Indian accents. Any other code is passed through.
LANGUAGES = {"en": "en-IN", "hi": "hi-IN"}


class STTError(RuntimeError):
    """Expected, user-fixable failure (no mic, no internet, bad file...)."""


@dataclass
class Transcript:
    text: str
    confidence: float | None  # 0..1, Google does not always provide it


# --------------------------------------------------------------------------- #
# Pure helpers (easy to unit-test, no microphone needed)
# --------------------------------------------------------------------------- #
def resolve_language(name: str) -> str:
    """'en' -> 'en-IN', 'hi' -> 'hi-IN', 'en-US' -> 'en-US'."""
    return LANGUAGES.get(name.lower(), name)


def parse_google_response(response) -> Transcript:
    """Turn recognize_google(show_all=True) output into a Transcript.

    Google returns ``{"alternative": [{"transcript": ..., "confidence": ...}],
    "final": True}`` on success, or an empty list when nothing was understood.
    """
    if not isinstance(response, dict) or not response.get("alternative"):
        raise sr.UnknownValueError()
    best = response["alternative"][0]
    text = best.get("transcript", "").strip()
    if not text:
        raise sr.UnknownValueError()
    return Transcript(text=text, confidence=best.get("confidence"))


def rms_level(audio: sr.AudioData) -> float:
    """Root-mean-square loudness (0..32768) of the clip, as 16-bit samples.

    Handy for the noise experiment: compare the RMS of quiet vs noisy rooms.
    """
    samples = array("h")
    samples.frombytes(audio.get_raw_data(convert_rate=None, convert_width=2))
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


def clip_seconds(audio: sr.AudioData) -> float:
    return len(audio.frame_data) / (audio.sample_rate * audio.sample_width)


def append_csv(path: Path, row: dict) -> None:
    """Append one result row (creates the file + header on first use)."""
    new_file = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(row))
        if new_file:
            writer.writeheader()
        writer.writerow(row)


# --------------------------------------------------------------------------- #
# Recognition
# --------------------------------------------------------------------------- #
def transcribe(recognizer: sr.Recognizer, audio: sr.AudioData, language: str) -> Transcript:
    """Send audio to Google's free Web Speech API and return the best guess.

    Raises STTError for network/service problems and sr.UnknownValueError when
    the speech could not be understood (the caller decides how to show that).
    """
    try:
        response = recognizer.recognize_google(audio, language=language, show_all=True)
    except sr.RequestError as exc:
        raise STTError(f"Speech service unreachable (check internet): {exc}") from exc
    return parse_google_response(response)


def make_recognizer(fixed_threshold: int | None, pause: float) -> sr.Recognizer:
    rec = sr.Recognizer()
    rec.pause_threshold = pause  # seconds of silence that end a phrase
    if fixed_threshold:
        rec.energy_threshold = fixed_threshold
        rec.dynamic_energy_threshold = False
    else:
        rec.dynamic_energy_threshold = True  # keep adapting to room noise
    return rec


def report(args, recognizer, audio, mode: str) -> Transcript | None:
    """Transcribe one clip, print the outcome, optionally log it. Never raises
    for 'normal' failures, so the listening loop keeps running."""
    language = resolve_language(args.lang)
    started = time.perf_counter()
    try:
        result = transcribe(recognizer, audio, language)
    except sr.UnknownValueError:
        print("  (could not understand audio - try again)")
        result = None
    except STTError as exc:
        print(f"  [error] {exc}")
        return None
    elapsed = time.perf_counter() - started

    if result:
        conf = f"{result.confidence:.0%}" if result.confidence is not None else "n/a"
        print(f"  You said: {result.text}   (confidence: {conf}, {elapsed:.1f}s)")

    if args.save_wav:
        args.save_wav.write_bytes(audio.get_wav_data())
    if args.log:
        append_csv(args.log, {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "mode": mode,
            "language": language,
            "noise_threshold": round(recognizer.energy_threshold, 1),
            "clip_rms": round(rms_level(audio), 1),
            "clip_seconds": round(clip_seconds(audio), 2),
            "confidence": "" if not result or result.confidence is None else round(result.confidence, 3),
            "recognized": bool(result),
            "text": result.text if result else "",
        })
    return result


# --------------------------------------------------------------------------- #
# Input sources
# --------------------------------------------------------------------------- #
def run_file(args, recognizer) -> None:
    """Transcribe an existing WAV/AIFF/FLAC file."""
    try:
        with sr.AudioFile(str(args.file)) as source:
            audio = recognizer.record(source)
    except (FileNotFoundError, ValueError) as exc:
        raise STTError(f"Cannot read '{args.file}' (use WAV/AIFF/FLAC): {exc}") from exc
    print(f"Transcribing {args.file} ...")
    report(args, recognizer, audio, mode="file")


def run_microphone(args, recognizer) -> None:
    """Listen on the microphone and print each phrase as it is recognised."""
    try:
        mic = sr.Microphone(device_index=args.device)
    except (AttributeError, OSError) as exc:
        # AttributeError is how SpeechRecognition reports a missing PyAudio.
        raise STTError(
            f"Microphone unavailable: {exc}\n"
            "  - Is PyAudio installed? (see README)\n"
            "  - Is a mic connected / permission granted? Try --list-mics."
        ) from exc

    with mic as source:
        print(f"Calibrating for background noise ({args.calibrate}s) - stay quiet...")
        recognizer.adjust_for_ambient_noise(source, duration=args.calibrate)
        print(f"Noise threshold set to {recognizer.energy_threshold:.0f}. "
              f"Speak in {resolve_language(args.lang)}. Ctrl+C to quit.\n")

        while True:
            print("Listening...")
            try:
                audio = recognizer.listen(
                    source, timeout=args.timeout, phrase_time_limit=args.phrase_limit
                )
            except sr.WaitTimeoutError:
                print("  (no speech detected)")
                if args.once:
                    return
                continue
            report(args, recognizer, audio, mode="mic")
            if args.once:
                return


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Microphone speech-to-text (English / Hindi).")
    p.add_argument("--lang", default="en",
                   help="en (default), hi, or any BCP-47 code such as en-US.")
    p.add_argument("--once", action="store_true", help="Recognise one phrase, then exit.")
    p.add_argument("--file", type=Path, help="Transcribe an audio file instead of the mic.")
    p.add_argument("--device", type=int, default=None, help="Microphone index (see --list-mics).")
    p.add_argument("--list-mics", action="store_true", help="List microphones and exit.")
    p.add_argument("--calibrate", type=float, default=1.0,
                   help="Seconds spent measuring background noise at start (default 1).")
    p.add_argument("--fixed-threshold", type=int, default=None, metavar="N",
                   help="Use a fixed energy threshold instead of auto-adjusting.")
    p.add_argument("--pause", type=float, default=0.8,
                   help="Seconds of silence that end a phrase (default 0.8).")
    p.add_argument("--timeout", type=float, default=10,
                   help="Give up waiting for speech to start after N seconds.")
    p.add_argument("--phrase-limit", type=float, default=15,
                   help="Max length of one phrase in seconds.")
    p.add_argument("--save-wav", type=Path, metavar="FILE", help="Save the last clip as WAV.")
    p.add_argument("--log", type=Path, metavar="CSV", help="Append each result to a CSV file.")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING,
                        format="%(levelname)s: %(message)s")

    if args.list_mics:
        try:
            for i, name in enumerate(sr.Microphone.list_microphone_names()):
                print(f"{i:>3}  {name}")
        except (AttributeError, OSError) as exc:
            print(f"Cannot list microphones (PyAudio missing?): {exc}", file=sys.stderr)
            return 1
        return 0

    recognizer = make_recognizer(args.fixed_threshold, args.pause)
    try:
        if args.file:
            run_file(args, recognizer)
        else:
            run_microphone(args, recognizer)
    except STTError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nBye!")
    return 0


if __name__ == "__main__":
    sys.exit(main())