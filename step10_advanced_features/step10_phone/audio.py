"""Phone audio. Twilio sends 8000 Hz mu-law: 1 byte per sample, 160 bytes = 20 ms."""
import array
import io
import math
import subprocess
import wave
from collections import deque


def _decode(byte):
    """One mu-law byte -> one 16-bit sample (G.711 standard)."""
    u = ~byte & 0xFF
    value = ((((u & 0x0F) << 3) + 0x84) << ((u >> 4) & 7)) - 0x84
    return -value if u & 0x80 else value


DECODE = [_decode(b) for b in range(256)]


def mulaw_to_pcm(data):
    return array.array("h", (DECODE[b] for b in data)).tobytes()


def pcm_to_mulaw(pcm):
    out = bytearray()
    for sample in array.array("h", pcm):
        sign = 0x80 if sample < 0 else 0
        sample = min(abs(sample), 32635) + 0x84
        exponent = sample.bit_length() - 8
        mantissa = (sample >> (exponent + 3)) & 0x0F
        out.append(~(sign | (exponent << 4) | mantissa) & 0xFF)
    return bytes(out)


def to_wav(pcm):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(pcm)
    return buffer.getvalue()


def any_to_mulaw(audio_bytes):
    """MP3/WAV from the TTS -> phone format, using ffmpeg."""
    result = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-ar", "8000", "-ac", "1", "-f", "mulaw", "pipe:1"],
        input=audio_bytes, capture_output=True, check=True, timeout=30)
    return result.stdout


class SpeechDetector:
    """Feed 20 ms frames. Returns the whole sentence (PCM) when the caller stops talking."""

    def __init__(self, threshold=500.0, start_frames=5, end_frames=35, max_frames=1000):
        self.threshold, self.start_frames = threshold, start_frames
        self.end_frames, self.max_frames = end_frames, max_frames
        self.levels = deque(maxlen=250)     # loudness of the last 5 seconds
        self.before = deque(maxlen=15)      # recent audio, so the first word is not cut
        self.sentence = None                # a list while the caller is talking
        self.speech_run = 0                 # loud frames in a row (used for barge-in)
        self.silence = 0

    def feed(self, frame):
        pcm = mulaw_to_pcm(frame)
        samples = array.array("h", pcm)
        level = math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0.0
        self.levels.append(level)
        # Background noise = the quietest 10% of recent frames. It is learned from ALL frames,
        # so a noisy line is learned too.
        noise = sorted(self.levels)[len(self.levels) // 10] if len(self.levels) >= 25 else 0.0
        loud = level >= max(self.threshold, noise * 3)
        self.speech_run = self.speech_run + 1 if loud else 0

        if self.sentence is None:
            self.before.append(pcm)
            if self.speech_run >= self.start_frames:
                self.sentence, self.silence = list(self.before), 0
            return None

        self.sentence.append(pcm)
        self.silence = 0 if loud else self.silence + 1
        if self.silence >= self.end_frames or len(self.sentence) >= self.max_frames:
            done = b"".join(self.sentence)
            self.sentence = None
            self.before.clear()
            return done
        return None