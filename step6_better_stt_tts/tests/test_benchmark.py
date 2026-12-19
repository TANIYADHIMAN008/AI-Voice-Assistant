"""Benchmark tests with fake services and generated WAV files."""
import random
import sys
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import benchmark as bm  # noqa: E402
import providers  # noqa: E402
from providers import sr, stt, tts  # noqa: E402


# ------------------------------------------------------------------ WER maths
@pytest.mark.parametrize("ref,hyp,errors,words", [
    ("the quick brown fox", "the quick brown fox", 0, 4),
    ("the quick brown fox", "The, quick brown FOX!", 0, 4),         # case and punctuation ignored
    ("the quick brown fox", "the quick red fox", 1, 4),              # substitution
    ("the quick brown fox", "the quick fox", 1, 4),                  # deletion
    ("the quick brown fox", "the quick brown fox jumps", 1, 4),      # insertion
    ("the quick brown fox", "", 4, 4),                               # nothing heard
    ("नमस्ते मेरा नाम मित्र है।", "नमस्ते मेरा नाम मित्र है", 0, 5),   # Hindi danda ignored
    ("ज़रा रुकिए", "जरा रुकिए", 0, 2),                                # nukta spelling does not matter
    ("आज मौसम कैसा है", "आज मौसम कैसे है", 1, 4),
])
def test_word_errors(ref, hyp, errors, words):
    assert bm.word_errors(ref, hyp) == (errors, words)


def test_table_and_money():
    table = bm.markdown_table(["A", "B"], [["1", "2"]])
    assert table.splitlines() == ["| A | B |", "|---|---|", "| 1 | 2 |"]
    assert bm.money(0, 1000) == "free" and bm.money(0.0045, 1000) == "$4.50"


# ------------------------------------------------------- prompts and samples
def test_parse_prompts_skips_comments_and_blanks(tmp_path):
    path = tmp_path / "p.txt"
    path.write_text("# comment\n\nen|Hello there\nhi|नमस्ते\nbadline\n", encoding="utf-8")
    assert bm.parse_prompts(path) == [("en", "Hello there"), ("hi", "नमस्ते")]


def test_shipped_prompts_file_has_both_languages():
    prompts = bm.parse_prompts(bm.HERE / "samples" / "prompts.txt")
    assert {lang for lang, _ in prompts} == {"en", "hi"} and len(prompts) >= 10


def write_wav(path: Path, seconds=1.0, rate=16000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(rate * seconds))


@pytest.fixture
def samples_dir(tmp_path):
    for name, text in [("en_01_quiet", "hello world"), ("en_02_noisy", "good morning"), ("hi_01_quiet", "आज मौसम कैसा है")]:
        write_wav(tmp_path / f"{name}.wav")
        (tmp_path / f"{name}.txt").write_text(text + "\n", encoding="utf-8")
    write_wav(tmp_path / "orphan.wav")                    # no matching text: ignored
    write_wav(tmp_path / "en_09.wav")                     # no .txt: ignored
    return tmp_path


def test_find_samples_and_filters(samples_dir):
    found = bm.find_samples(samples_dir)
    assert [(s.lang, s.tag) for s in found] == [("en", "quiet"), ("en", "noisy"), ("hi", "quiet")]
    assert [s.lang for s in bm.find_samples(samples_dir, lang="hi")] == ["hi"]
    assert [s.tag for s in bm.find_samples(samples_dir, tag="noisy")] == ["noisy"]
    assert found[2].reference == "आज मौसम कैसा है"


# ---------------------------------------------------------------- STT bench
class FakeSTT(providers.STTProvider):
    def __init__(self, label, answers, price=0.0, fail=False):
        self.name = self.label = label
        self.answers, self.price_per_min, self.fail = answers, price, fail

    def transcribe(self, audio, language):
        if self.fail:
            raise stt.STTError("service down")
        answer = self.answers.pop(0)
        if answer is None:
            raise sr.UnknownValueError()
        return answer


def test_stt_benchmark_scores_speed_and_cost(samples_dir):
    samples = bm.find_samples(samples_dir)
    exact = FakeSTT("exact", ["hello world", "good morning", "आज मौसम कैसा है"], price=0.0045)
    sloppy = FakeSTT("sloppy", ["hello word", None, "आज मौसम कैसे है"])         # 1 error, 2 (nothing heard), 1 error
    broken = FakeSTT("broken", [], fail=True)
    ticks = iter(x * 0.5 for x in range(100))                                    # every call "takes" 0.5 s
    results = bm.run_stt([exact, sloppy, broken], samples, load=bm.load_audio,
                         clock=lambda: next(ticks), progress=lambda m: None)
    rows = {(r[0], r[1], r[2]): r for r in bm.summarize_stt(results)}

    assert rows[("exact", "en", "quiet")][4] == "0.0%"
    assert rows[("exact", "en", "quiet")][6] == "$4.50"                          # 0.0045 USD x 1000 minutes
    assert rows[("sloppy", "en", "quiet")][4] == "50.0%"                         # 1 error in 2 words
    assert rows[("sloppy", "en", "noisy")][4] == "100.0%"                        # nothing heard = all words wrong
    assert rows[("sloppy", "hi", "quiet")][4] == "25.0%"
    assert rows[("exact", "en", "quiet")][5] == "0.50s"
    assert rows[("broken", "en", "quiet")][3:6] == ["0/1", "n/a", "n/a"]         # failures excluded, not scored
    assert rows[("sloppy", "en", "quiet")][6] == "free"


def test_stt_command_writes_markdown_and_csv(samples_dir, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bm.providers, "make_stt", lambda name: FakeSTT(name, ["hello world", "good morning", "आज मौसम कैसा है"]))
    out = tmp_path / "out"
    code = bm.main(["stt", "--samples", str(samples_dir), "--out", str(out), "--providers", "openai"])
    assert code == 0
    assert "| Service | Lang |" in (out / "results_stt.md").read_text(encoding="utf-8")
    csv_text = (out / "results_stt.csv").read_text(encoding="utf-8")
    assert "en_01_quiet.wav" in csv_text and "आज मौसम कैसा है" in csv_text


def test_stt_command_without_samples_explains(tmp_path, capsys):
    assert bm.main(["stt", "--samples", str(tmp_path), "--out", str(tmp_path)]) == 1
    assert "Record some first" in capsys.readouterr().err


# ---------------------------------------------------------------- TTS bench
class FakeTTS(providers.TTSProvider):
    def __init__(self, name, price=0.0, fail=False):
        self.name = self.label = name
        self.price_per_1k_chars, self.fail = price, fail

    def synthesize(self, text, lang):
        if self.fail:
            raise tts.TTSError("no voice")
        return f"{self.name}:{text}".encode(), "mp3"


def test_tts_benchmark_saves_audio_and_summarises(tmp_path):
    sentences = [("en", "Hello"), ("en", "Good morning"), ("hi", "नमस्ते")]
    ticks = iter(x * 0.25 for x in range(100))
    results = bm.run_tts([FakeTTS("cheap", 0.0), FakeTTS("pro", 0.04), FakeTTS("bad", fail=True)],
                         sentences, tmp_path, clock=lambda: next(ticks), progress=lambda m: None)
    assert (tmp_path / "pro_en_01.mp3").read_bytes() == b"pro:Hello"
    rows = {(r[0], r[1]): r for r in bm.summarize_tts(results)}
    assert rows[("pro", "en")][2:] == ["2/2", "0.25s", "$40.00"]
    assert rows[("cheap", "hi")][4] == "free"
    assert rows[("bad", "en")][2:4] == ["0/2", "n/a"]


def test_blind_rating_hides_names_and_averages(tmp_path):
    results = bm.run_tts([FakeTTS("a"), FakeTTS("b")], [("en", "Hello")], tmp_path, progress=lambda m: None)
    answers = iter(["r", "5", "3"])                      # replay once, then rate both clips
    played = []
    ratings = bm.blind_rating(results, played.append, ask=lambda prompt: next(answers), rng=random.Random(1))
    assert len(played) == 3 and sorted(sum(ratings.values(), [])) == [3, 5]
    rows = bm.summarize_tts(results, ratings)
    assert {r[5] for r in rows} == {"5.0 / 5", "3.0 / 5"}


def test_tts_command_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(bm.providers, "make_tts", lambda name: FakeTTS(name))
    code = bm.main(["tts", "--out", str(tmp_path), "--providers", "gtts", "--count", "1"])
    assert code == 0
    assert (tmp_path / "tts_out" / "gtts_en_01.mp3").exists() and (tmp_path / "results_tts.md").exists()


def test_missing_key_is_a_clean_error(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(bm.providers, "load_env", lambda: None)
    write_wav(tmp_path / "en_01.wav")
    (tmp_path / "en_01.txt").write_text("hello", encoding="utf-8")
    assert bm.main(["stt", "--samples", str(tmp_path), "--out", str(tmp_path), "--providers", "openai"]) == 1
    assert "OPENAI_API_KEY is missing" in capsys.readouterr().err