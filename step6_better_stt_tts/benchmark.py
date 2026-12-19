#!/usr/bin/env python3
"""
Step 6 benchmark: compare the new services with steps 1 and 2
=============================================================

    python benchmark.py record --lang en --tag quiet     # record test sentences from the mic
    python benchmark.py stt                              # accuracy + speed + cost of each STT
    python benchmark.py tts [--listen]                   # speed + cost (+ blind quality rating) of each voice

STT accuracy = word error rate (WER) against the sentence you were asked to read:
    WER = (substitutions + insertions + deletions) / words in the reference     (lower is better)
Speed       = seconds from sending the audio to getting the text (or the sound file).
Cost        = from the price tables in providers.py.

Every run writes a CSV and a Markdown table you can paste straight into the report.
"""

from __future__ import annotations

import argparse
import csv
import random
import re
import statistics
import sys
import time
import unicodedata
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

import providers
from providers import sr, stt, tts

HERE = Path(__file__).resolve().parent
_WORD = re.compile(r"[a-z0-9\u0900-\u0963\u0966-\u097F]+")


# =========================================================================== #
# Text helpers: word error rate
# =========================================================================== #
def normalize_words(text: str) -> list[str]:
    """Lower-case, drop punctuation and the Hindi nukta dot, split into words."""
    return _WORD.findall(unicodedata.normalize("NFD", text.lower()).replace("\u093c", ""))


def edit_distance(a: Sequence[str], b: Sequence[str]) -> int:
    """Word-level Levenshtein distance (insert / delete / substitute cost 1)."""
    previous = list(range(len(b) + 1))
    for i, word_a in enumerate(a, 1):
        current = [i]
        for j, word_b in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1,
                               previous[j - 1] + (word_a != word_b)))
        previous = current
    return previous[-1]


def word_errors(reference: str, hypothesis: str) -> tuple[int, int]:
    """(number of word errors, number of reference words)."""
    ref, hyp = normalize_words(reference), normalize_words(hypothesis)
    return edit_distance(ref, hyp), len(ref)


def markdown_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def money(price: float, factor: float) -> str:
    return "free" if price == 0 else f"${price * factor:,.2f}"


# =========================================================================== #
# Test sentences and samples
# =========================================================================== #
def parse_prompts(path: Path) -> list[tuple[str, str]]:
    """Read 'lang|sentence' lines."""
    prompts = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        lang, _, text = line.partition("|")
        if text.strip():
            prompts.append((lang.strip().lower(), text.strip()))
    return prompts


@dataclass
class Sample:
    path: Path
    lang: str
    tag: str          # recording condition, e.g. "quiet" or "noisy" ('' if none)
    reference: str


_SAMPLE_NAME = re.compile(r"^(?P<lang>[a-z]{2})_(?P<n>\d+)(?:_(?P<tag>[A-Za-z0-9-]+))?$")


def find_samples(folder: Path, lang: str | None = None, tag: str | None = None) -> list[Sample]:
    """Every <lang>_<nn>[_<tag>].wav that has a matching .txt with the reference."""
    samples = []
    for wav in sorted(folder.glob("*.wav")):
        match = _SAMPLE_NAME.match(wav.stem)
        txt = wav.with_suffix(".txt")
        if not match or not txt.exists():
            continue
        if (lang and match["lang"] != lang) or (tag and (match["tag"] or "") != tag):
            continue
        samples.append(Sample(wav, match["lang"], match["tag"] or "", txt.read_text(encoding="utf-8").strip()))
    return samples


def load_audio(path: Path) -> sr.AudioData:
    with sr.AudioFile(str(path)) as source:
        return sr.Recognizer().record(source)


def audio_seconds(audio: sr.AudioData) -> float:
    return len(audio.frame_data) / (audio.sample_rate * audio.sample_width)


# =========================================================================== #
# STT benchmark
# =========================================================================== #
@dataclass
class SttResult:
    provider: str
    price_per_min: float
    sample: Sample
    seconds: float            # length of the audio
    latency: float            # seconds taken by the service
    errors: int = 0
    ref_words: int = 0
    heard: str = ""
    failure: str | None = None    # set when the service call failed (excluded from the averages)


def run_stt(providers_: Sequence[providers.STTProvider], samples: Sequence[Sample],
            load: Callable[[Path], sr.AudioData] = load_audio,
            clock: Callable[[], float] = time.perf_counter,
            progress: Callable[[str], None] = print) -> list[SttResult]:
    results = []
    for sample in samples:
        audio = load(sample.path)
        for provider in providers_:
            started = clock()
            heard, failure = "", None
            try:
                heard = provider.transcribe(audio, sample.lang)
            except sr.UnknownValueError:
                heard = ""                      # heard nothing useful: every word counts as an error
            except (stt.STTError, OSError) as exc:
                failure = str(exc)
            latency = clock() - started
            errors, ref_words = word_errors(sample.reference, heard)
            results.append(SttResult(provider.label, provider.price_per_min, sample, audio_seconds(audio),
                                     latency, errors, ref_words, heard, failure))
            status = f"FAILED: {failure}" if failure else f"{errors}/{ref_words} word errors, {latency:.2f}s"
            progress(f"  {sample.path.name:<18} {provider.label:<28} {status}")
    return results


def summarize_stt(results: Sequence[SttResult]) -> list[list[str]]:
    groups: dict[tuple, list[SttResult]] = {}
    for r in results:
        groups.setdefault((r.provider, r.sample.lang, r.sample.tag), []).append(r)
    rows = []
    for (label, lang, tag), items in groups.items():
        ok = [r for r in items if r.failure is None]
        if ok:
            wer = 100 * sum(r.errors for r in ok) / max(1, sum(r.ref_words for r in ok))
            speed = f"{statistics.median(r.latency for r in ok):.2f}s"
            wer_text = f"{wer:.1f}%"
        else:
            wer_text = speed = "n/a"
        rows.append([label, lang, tag or "-", f"{len(ok)}/{len(items)}", wer_text, speed,
                     money(items[0].price_per_min, 1000)])
    return rows


STT_HEADERS = ["Service", "Lang", "Condition", "Files OK", "WER (lower = better)",
               "Median time", "Cost per 1,000 min"]


# =========================================================================== #
# TTS benchmark
# =========================================================================== #
@dataclass
class TtsResult:
    provider: str
    price_per_1k: float
    lang: str
    chars: int
    latency: float
    path: Path | None
    failure: str | None = None


def run_tts(providers_: Sequence[providers.TTSProvider], sentences: Sequence[tuple[str, str]],
            out_dir: Path, clock: Callable[[], float] = time.perf_counter,
            progress: Callable[[str], None] = print) -> list[TtsResult]:
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for provider in providers_:
        for index, (lang, text) in enumerate(sentences, 1):
            started = clock()
            path, failure = None, None
            try:
                audio, ext = provider.synthesize(text, lang)
                latency = clock() - started
                path = out_dir / f"{provider.name}_{lang}_{index:02d}.{ext}"
                path.write_bytes(audio)
            except tts.TTSError as exc:
                latency, failure = clock() - started, str(exc)
            results.append(TtsResult(provider.label, provider.price_per_1k_chars, lang, len(text),
                                     latency, path, failure))
            progress(f"  {provider.label:<28} {lang} #{index}: " +
                     (f"FAILED: {failure}" if failure else f"{latency:.2f}s for {len(text)} characters"))
    return results


def summarize_tts(results: Sequence[TtsResult], ratings: dict[str, list[int]] | None = None) -> list[list[str]]:
    groups: dict[tuple, list[TtsResult]] = {}
    for r in results:
        groups.setdefault((r.provider, r.lang), []).append(r)
    rows = []
    for (label, lang), items in groups.items():
        ok = [r for r in items if r.failure is None]
        speed = f"{statistics.median(r.latency for r in ok):.2f}s" if ok else "n/a"
        row = [label, lang, f"{len(ok)}/{len(items)}", speed, money(items[0].price_per_1k, 1000)]
        if ratings is not None:
            scores = [s for r in ok if r.path for s in ratings.get(str(r.path), [])]
            row.append(f"{statistics.mean(scores):.1f} / 5" if scores else "-")
        rows.append(row)
    return rows


def blind_rating(results: Sequence[TtsResult], play: Callable[[Path], None],
                 ask: Callable[[str], str] = input, rng: random.Random | None = None) -> dict[str, list[int]]:
    """Play every clip in random order WITHOUT naming the service; you score 1-5."""
    clips = [r for r in results if r.path]
    (rng or random.Random()).shuffle(clips)
    ratings: dict[str, list[int]] = {}
    for number, clip in enumerate(clips, 1):
        while True:
            print(f"Clip {number}/{len(clips)} ({clip.lang})")
            play(clip.path)
            answer = ask("  Rate 1 (bad) to 5 (very natural), or r to replay: ").strip().lower()
            if answer in {"1", "2", "3", "4", "5"}:
                ratings.setdefault(str(clip.path), []).append(int(answer))
                break
    return ratings


TTS_HEADERS = ["Voice", "Lang", "Clips OK", "Median time", "Cost per 1M characters"]


# =========================================================================== #
# Commands
# =========================================================================== #
def _choose(names: Sequence[str] | None, available: list[str], maker) -> list:
    """Build the requested providers; with no request use everything you have a key for."""
    return [maker(n) for n in (names or available)]


def cmd_record(args) -> int:
    prompts = [(l, t) for l, t in parse_prompts(args.prompts) if args.lang in (None, l)]
    if not prompts:
        print("No test sentences found for that language.", file=sys.stderr)
        return 1
    try:
        mic = sr.Microphone(device_index=args.device)
    except (AttributeError, OSError) as exc:
        print(f"[error] Microphone unavailable: {exc}", file=sys.stderr)
        return 1
    recognizer = sr.Recognizer()
    args.samples.mkdir(parents=True, exist_ok=True)
    with mic as source:
        print("Calibrating for background noise - stay quiet...")
        recognizer.adjust_for_ambient_noise(source, duration=1.0)
    counters: dict[str, int] = {}
    for lang, text in prompts:
        counters[lang] = counters.get(lang, 0) + 1
        name = f"{lang}_{counters[lang]:02d}" + (f"_{args.tag}" if args.tag else "")
        print(f"\n[{lang}] Read aloud:\n    {text}")
        input("Press Enter, then start speaking... ")
        with mic as source:
            audio = recognizer.listen(source, timeout=10, phrase_time_limit=20)
        (args.samples / f"{name}.wav").write_bytes(audio.get_wav_data(convert_rate=16000, convert_width=2))
        (args.samples / f"{name}.txt").write_text(text + "\n", encoding="utf-8")
        print(f"  saved {name}.wav")
    return 0


def cmd_stt(args) -> int:
    samples = find_samples(args.samples, args.lang, args.tag)
    if not samples:
        print(f"No samples in {args.samples}. Record some first:  python benchmark.py record", file=sys.stderr)
        return 1
    services = _choose(args.providers, providers.available_stt(), providers.make_stt)
    print(f"Testing {len(services)} service(s) on {len(samples)} recording(s)...")
    results = run_stt(services, samples)
    rows = summarize_stt(results)
    table = markdown_table(STT_HEADERS, rows)
    print("\n" + table)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results_stt.md").write_text(table + "\n", encoding="utf-8")
    with (args.out / "results_stt.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["service", "file", "lang", "condition", "audio_s", "latency_s", "word_errors",
                         "ref_words", "failure", "reference", "heard"])
        for r in results:
            writer.writerow([r.provider, r.sample.path.name, r.sample.lang, r.sample.tag, f"{r.seconds:.2f}",
                             f"{r.latency:.3f}", r.errors, r.ref_words, r.failure or "",
                             r.sample.reference, r.heard])
    print(f"\nSaved {args.out / 'results_stt.md'} and results_stt.csv")
    return 0


def cmd_tts(args) -> int:
    prompts = parse_prompts(args.prompts)
    sentences = []
    for lang in ("en", "hi"):
        sentences += [p for p in prompts if p[0] == lang][:args.count]
    services = _choose(args.providers, providers.available_tts(), providers.make_tts)
    print(f"Testing {len(services)} voice(s) on {len(sentences)} sentence(s)...")
    results = run_tts(services, sentences, args.out / "tts_out")
    ratings = None
    if args.listen:
        print("\nBlind listening test: you will not be told which service is speaking.")
        ratings = blind_rating(results, providers.tts.play_audio_file)
    headers = TTS_HEADERS + (["Your rating"] if ratings is not None else [])
    table = markdown_table(headers, summarize_tts(results, ratings))
    print("\n" + table)
    (args.out / "results_tts.md").write_text(table + "\n", encoding="utf-8")
    print(f"\nSaved {args.out / 'results_tts.md'}; audio files are in {args.out / 'tts_out'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Benchmark speech services (accuracy, speed, cost).")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp):
        sp.add_argument("--prompts", type=Path, default=HERE / "samples" / "prompts.txt")
        sp.add_argument("--samples", type=Path, default=HERE / "samples", help="Folder with the recordings.")
        sp.add_argument("--out", type=Path, default=HERE / "results", help="Where result files are written.")

    rec = sub.add_parser("record", help="Record the test sentences with your microphone.")
    common(rec)
    rec.add_argument("--lang", choices=("en", "hi"), default=None)
    rec.add_argument("--tag", default="", help='Condition label, e.g. "quiet" or "noisy" (goes in the file name).')
    rec.add_argument("--device", type=int, default=None)
    rec.set_defaults(func=cmd_record)

    s = sub.add_parser("stt", help="Compare speech-to-text services.")
    common(s)
    s.add_argument("--providers", nargs="+", choices=providers.STT_NAMES, help="Default: every service you have a key for.")
    s.add_argument("--lang", choices=("en", "hi"), default=None)
    s.add_argument("--tag", default=None, help="Only recordings with this condition label.")
    s.set_defaults(func=cmd_stt)

    t = sub.add_parser("tts", help="Compare text-to-speech voices.")
    common(t)
    t.add_argument("--providers", nargs="+", choices=providers.TTS_NAMES, help="Default: every voice you have a key for.")
    t.add_argument("--count", type=int, default=3, help="Sentences per language (default 3).")
    t.add_argument("--listen", action="store_true", help="Blind listening test: rate each clip 1-5.")
    t.set_defaults(func=cmd_tts)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    providers.load_env()
    try:
        return args.func(args)
    except (stt.STTError, tts.TTSError) as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130


if __name__ == "__main__":
    sys.exit(main())