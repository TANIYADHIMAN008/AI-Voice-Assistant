#!/usr/bin/env python3
"""
Voice client for the assistant API  (Step 8 demo)
=================================================

    microphone --> POST /transcribe --> POST /chat (-> n8n workflow) --> POST /speak --> speaker

This is how you trigger an n8n action by voice:  say "Send a message to my team that
I will be late"  and the message appears in Slack/Discord, then the assistant says so.

    python voice_client.py                      # speak English to http://localhost:8000
    python voice_client.py --lang hi            # Hindi
    python voice_client.py --text               # type instead of speaking (no microphone)
    python voice_client.py --no-speak           # print replies, do not play audio
    python voice_client.py --api-key SECRET     # if the API sets API_ACCESS_KEY
Say "exit" (or press Ctrl+C) to stop.
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
from pathlib import Path
from typing import Callable

import requests

EXIT_WORDS = {"exit", "quit", "एग्जिट", "एक्जिट", "बंद"}


class ClientError(Exception):
    """The API answered with an error (or could not be reached)."""

    def __init__(self, message: str, code: str = "client_error") -> None:
        super().__init__(message)
        self.code = code


def wants_to_exit(text: str) -> bool:
    words = re.findall(r"[a-z0-9\u0900-\u0963\u0966-\u097F]+", text.lower().replace("\u093c", ""))
    return bool(words) and (words[0] in EXIT_WORDS or (len(words) <= 3 and any(w in EXIT_WORDS for w in words)))


class ApiClient:
    """Thin wrapper around the HTTP API."""

    def __init__(self, base_url: str, api_key: str | None = None, timeout: float = 90.0, http=None) -> None:
        self.base_url, self.api_key, self.timeout = base_url.rstrip("/"), api_key, timeout
        self._http = http or requests

    def _call(self, method: str, path: str, **kwargs):
        headers = {"X-API-Key": self.api_key} if self.api_key else {}
        try:
            resp = self._http.request(method, self.base_url + path, headers=headers, timeout=self.timeout, **kwargs)
        except requests.RequestException as exc:
            raise ClientError(f"Cannot reach the API at {self.base_url}: {type(exc).__name__}", "unreachable") from exc
        if resp.status_code >= 400:
            try:
                error = resp.json()["error"]
                raise ClientError(f"{error['message']} ({error['code']})", error["code"])
            except (ValueError, KeyError, TypeError):
                raise ClientError(f"API error: HTTP {resp.status_code}", "http_error") from None
        return resp

    def transcribe(self, wav: bytes, language: str) -> str:
        resp = self._call("POST", "/transcribe", files={"file": ("speech.wav", wav, "audio/wav")},
                          data={"language": language})
        return resp.json()["text"]

    def chat(self, text: str, session_id: str | None) -> dict:
        payload = {"message": text}
        if session_id:
            payload["session_id"] = session_id
        return self._call("POST", "/chat", json=payload).json()

    def speak(self, text: str) -> tuple[bytes, str]:
        resp = self._call("POST", "/speak", json={"text": text})
        return resp.content, "mp3" if "mpeg" in resp.headers.get("content-type", "") else "wav"


class VoiceClient:
    def __init__(self, api: ApiClient, hear: Callable[[], str | None], play: Callable[[bytes, str], None] | None,
                 out: Callable[[str], None] = print, echo_input: bool = True) -> None:
        self.api, self.hear, self.play, self.out = api, hear, play, out
        self.echo_input = echo_input          # False when the user typed (the terminal already shows it)
        self.session_id: str | None = None

    def run(self) -> int:
        self.out("Ready. Say 'exit' to stop.")
        while True:
            try:
                text = self.hear()
            except EOFError:
                return 0
            except ClientError as exc:
                if exc.code == "no_speech_recognized":
                    self.out("  (I did not catch that)")
                else:
                    self.out(f"  [error] {exc}")
                continue
            if not text:
                continue
            if self.echo_input:
                self.out(f"You: {text}")
            if wants_to_exit(text):
                return 0
            try:
                result = self.api.chat(text, self.session_id)
                self.session_id = result["session_id"]
            except ClientError as exc:
                self.out(f"  [error] {exc}")
                continue
            self.out(f"Bot: {result['reply']}")
            if result.get("action", "none") != "none":
                self.out(f"  [n8n action: {result['action']}]")
            self.speak(result["reply"])

    def speak(self, text: str) -> None:
        if self.play is None:
            return
        try:
            audio, ext = self.api.speak(text)
            self.play(audio, ext)
        except ClientError as exc:
            self.out(f"  [could not speak: {exc}]")


def make_mic_hearer(api: ApiClient, language: str, device: int | None, timeout: float = 10, phrase_limit: float = 15):
    import speech_recognition as sr
    try:
        mic = sr.Microphone(device_index=device)
    except (AttributeError, OSError) as exc:
        raise SystemExit(f"Microphone unavailable ({exc}). Is PyAudio installed? Try --text instead.")
    recognizer = sr.Recognizer()
    with mic as source:
        print("Calibrating for background noise - stay quiet...")
        recognizer.adjust_for_ambient_noise(source, duration=1.0)

    def hear() -> str | None:
        print("\nListening...")
        try:
            with mic as source:
                audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
        except sr.WaitTimeoutError:
            return None
        return api.transcribe(audio.get_wav_data(convert_rate=16000, convert_width=2), language)
    return hear


def make_player() -> Callable[[bytes, str], None]:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "step1_tts"))
    import tts  # step 1: tts.play_audio_file

    def play(audio: bytes, ext: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"reply.{ext}"
            path.write_bytes(audio)
            tts.play_audio_file(path)
    return play


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(description="Talk to the assistant API by voice.")
    p.add_argument("--api", default="http://localhost:8000", help="Base URL of the API.")
    p.add_argument("--api-key", default=None, help="X-API-Key, if the API requires one.")
    p.add_argument("--lang", choices=("en", "hi"), default="en", help="Language you speak.")
    p.add_argument("--text", action="store_true", help="Type instead of speaking.")
    p.add_argument("--no-speak", action="store_true", help="Do not play the spoken reply.")
    p.add_argument("--device", type=int, default=None, help="Microphone index.")
    args = p.parse_args(argv)

    api = ApiClient(args.api, args.api_key)
    hear = (lambda: input("You: ").strip()) if args.text else make_mic_hearer(api, args.lang, args.device)
    play = None if args.no_speak else make_player()
    try:
        return VoiceClient(api, hear, play, echo_input=not args.text).run()
    except KeyboardInterrupt:
        print("\nBye!")
        return 0


if __name__ == "__main__":
    sys.exit(main())