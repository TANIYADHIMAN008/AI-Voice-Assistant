"""The WebSocket protocol of the web UI.

One connection = one browser tab. Everything is JSON text frames (audio is base64 inside JSON),
which keeps the protocol easy to read, log and test.

Browser -> server
    {"type": "audio", "data": "<base64>", "mime": "audio/webm", "language": "en", "session_id": "abc"?, "speak": true}
    {"type": "text",  "text": "What is the weather in Mumbai?", "session_id": "abc"?, "speak": true}
    {"type": "reset", "session_id": "abc"}          forget the conversation
    {"type": "ping"}
    {"type": "auth",  "api_key": "..."}             FIRST message, only if the server sets API_ACCESS_KEY

Server -> browser, in this order for one turn
    {"type": "ready", ...}                          once, after connecting (and authenticating)
    {"type": "status", "stage": "transcribing"}     (audio only)
    {"type": "transcript", "text": "...", "stt_ms": 812, ...}
    {"type": "status", "stage": "thinking"}
    {"type": "reply", "text": "...", "action": "none", "session_id": "...", "llm_ms": 950}   <- text shows up NOW
    {"type": "status", "stage": "speaking"}
    {"type": "audio", "index": 0, "last": false, "mime": "audio/mpeg", "data": "<base64>"}   one per sentence
    {"type": "done", "timings": {"stt_ms": .., "llm_ms": .., "first_audio_ms": .., "total_ms": ..}}
    {"type": "error", "code": "...", "message": "...", "request_id": "..."}   the connection stays open

Why it feels fast: the reply text is sent as soon as the assistant has it, and the voice is generated
one sentence at a time, so the first sentence plays while the others are still being synthesised.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import re
import secrets
import time
import uuid
from dataclasses import dataclass
from urllib.parse import urlparse

from fastapi import FastAPI, WebSocket
from starlette.concurrency import run_in_threadpool
from starlette.websockets import WebSocketDisconnect

import web_ui  # noqa: F401  (puts step8_n8n on the import path)
import n8n_api  # noqa: F401  (puts step7_api on the import path)
import speech_recognition as sr
import llm
import stt
import tts
from voice_api.audio import UnsupportedAudio, audio_seconds, decode_audio
from voice_api.errors import ApiError
from voice_api.logging_setup import LOGGER_NAME, request_id_var

log = logging.getLogger(LOGGER_NAME)

LANGUAGES = ("en", "hi")
MAX_TEXT_CHARS = 2000
SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SENTENCE_END = re.compile(r"(?<=[.!?\u0964])\s+")      # . ! ? and the Hindi danda


class BadMessage(ValueError):
    """The browser sent something invalid."""


# --------------------------------------------------------------------------- #
# Pure helpers
# --------------------------------------------------------------------------- #
def split_sentences(text: str, max_chunks: int = 5, min_chars: int = 25) -> list[str]:
    """Split a reply into chunks to synthesise one by one. Tiny pieces are merged into their
    neighbour (very short audio clips sound choppy) and there are at most `max_chunks`."""
    parts = [p.strip() for p in _SENTENCE_END.split(text.strip()) if p.strip()]
    chunks: list[str] = []
    for part in parts:
        if chunks and len(chunks[-1]) < min_chars:
            chunks[-1] += " " + part
        else:
            chunks.append(part)
    if len(chunks) > 1 and len(chunks[-1]) < min_chars:
        last = chunks.pop()
        chunks[-1] += " " + last
    while len(chunks) > max_chunks:
        last = chunks.pop()
        chunks[-1] += " " + last
    return chunks


def origin_allowed(origin: str | None, host: str | None, allowed: tuple[str, ...]) -> bool:
    """Blocks other websites from opening your assistant's WebSocket (cross-site hijacking).

    Non-browser clients send no Origin header and are allowed. A browser page is allowed when it was
    served by this same server, or its origin is listed explicitly in CORS_ORIGINS ("*" does NOT count)."""
    if not origin:
        return True
    if urlparse(origin).netloc == host:
        return True
    return origin in allowed


def describe_error(exc: Exception) -> tuple[str, str] | None:
    """(code, message) for failures we expect, None for real bugs."""
    if isinstance(exc, ApiError):
        return exc.code, exc.message
    if isinstance(exc, llm.LLMError):
        return ("llm_unavailable" if exc.fatal else "llm_error"), str(exc)
    if isinstance(exc, stt.STTError):
        return "stt_error", str(exc)
    if isinstance(exc, sr.UnknownValueError):
        return "no_speech_recognized", "No speech could be recognised in the audio."
    if isinstance(exc, tts.TTSError):
        return "tts_error", str(exc)
    if isinstance(exc, UnsupportedAudio):
        return "unsupported_audio", str(exc)
    if isinstance(exc, BadMessage):
        return "bad_message", str(exc)
    return None


@dataclass
class ChatTurn:
    session_id: str
    created: bool
    reply: str
    action: str


def chat_turn(app: FastAPI, session_id: str | None, text: str) -> ChatTurn:
    """One question -> answer using the n8n workflow if configured, else the LLM directly.
    Same memory rules as the HTTP /chat: a failed turn leaves nothing behind."""
    services, settings, n8n = app.state.services, app.state.settings, app.state.n8n
    session, created = services.sessions.get_or_create(session_id, settings.history_messages)
    with session.lock:
        if n8n is not None:
            result = n8n.chat(session.id, text, session.conversation.history())
            reply, action = result.reply, result.action
        else:
            reply = services.llm().reply(session.conversation.messages_for(text), services.system_prompt())
            action = "none"
        session.conversation.add_exchange(text, reply)
    return ChatTurn(session.id, created, reply, action)


# --------------------------------------------------------------------------- #
# One browser connection
# --------------------------------------------------------------------------- #
class Connection:
    def __init__(self, websocket: WebSocket, app: FastAPI) -> None:
        self.ws, self.app = websocket, app
        self.services, self.settings = app.state.services, app.state.settings

    async def send(self, **event) -> None:
        await self.ws.send_json(event)

    async def error(self, code: str, message: str) -> None:
        await self.send(type="error", code=code, message=message, request_id=request_id_var.get())

    # ---- lifecycle -------------------------------------------------------------
    async def run(self) -> None:
        if not origin_allowed(self.ws.headers.get("origin"), self.ws.headers.get("host"),
                              tuple(o for o in self.settings.cors_origins if o != "*")):
            log.warning("websocket refused: origin %s", self.ws.headers.get("origin"))
            await self.ws.close(code=4403)
            return
        await self.ws.accept()
        if self.settings.access_key and not await self._authenticate():
            return
        n8n = self.app.state.n8n
        await self.send(type="ready", version=web_ui.__version__, chat_engine="n8n" if n8n else "direct",
                        languages=list(LANGUAGES), auth_required=bool(self.settings.access_key))
        log.info("websocket connected")
        try:
            while True:
                message = await self.ws.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if message.get("text") is None:
                    await self.error("bad_message", "Send JSON text frames (audio goes base64-encoded inside JSON).")
                    continue
                await self._handle(message["text"])
        except WebSocketDisconnect:
            pass
        log.info("websocket closed")

    async def _authenticate(self) -> bool:
        """With API_ACCESS_KEY set, the first message must be {"type": "auth", "api_key": ...}
        (browsers cannot put headers on a WebSocket, and a key in the URL would end up in logs)."""
        try:
            raw = await asyncio.wait_for(self.ws.receive_text(), timeout=10)
            msg = json.loads(raw)
        except (asyncio.TimeoutError, WebSocketDisconnect, ValueError):
            msg = {}
        key = msg.get("api_key") if isinstance(msg, dict) and msg.get("type") == "auth" else None
        if isinstance(key, str) and secrets.compare_digest(key.encode(), self.settings.access_key.encode()):
            return True
        try:
            await self.error("unauthorized", "Missing or invalid API key.")
            await self.ws.close(code=4401)
        except (WebSocketDisconnect, RuntimeError):
            pass
        return False

    # ---- one message ----------------------------------------------------------------
    async def _handle(self, raw: str) -> None:
        token = request_id_var.set(uuid.uuid4().hex[:8])
        try:
            try:
                msg = json.loads(raw)
            except ValueError:
                msg = None
            if not isinstance(msg, dict) or "type" not in msg:
                raise BadMessage("Expected a JSON object with a 'type'.")
            kind = msg["type"]
            if kind == "ping":
                await self.send(type="pong")
            elif kind == "reset":
                sid = msg.get("session_id")
                if isinstance(sid, str):
                    self.services.sessions.delete(sid)
                await self.send(type="reset_done")
            elif kind in ("text", "audio"):
                await self._turn(kind, msg)
            else:
                raise BadMessage(f"Unknown message type '{kind}'.")
        except WebSocketDisconnect:
            raise
        except Exception as exc:                          # the connection must survive any single failure
            described = describe_error(exc)
            if described:
                log.warning("%s: %s", *described)
                await self.error(*described)
            else:
                log.exception("unhandled error")
                await self.error("internal_error", "Something went wrong on the server.")
        finally:
            request_id_var.reset(token)

    async def _turn(self, kind: str, msg: dict) -> None:
        started = time.perf_counter()
        language = msg.get("language", "en")
        if language not in LANGUAGES:
            raise BadMessage(f"language must be one of {', '.join(LANGUAGES)}.")
        session_id = msg.get("session_id") or None
        if session_id is not None and not (isinstance(session_id, str) and SESSION_ID.match(session_id)):
            raise BadMessage("session_id may only contain letters, digits, - and _ (max 64).")
        speak = bool(msg.get("speak", True))
        timings: dict[str, int] = {}

        if kind == "audio":
            data = self._decode_audio_field(msg.get("data"))
            await self.send(type="status", stage="transcribing")
            audio = await run_in_threadpool(decode_audio, data)
            provider = await run_in_threadpool(self.services.stt)
            t0 = time.perf_counter()
            text = await run_in_threadpool(provider.transcribe, audio, language)
            timings["stt_ms"] = int((time.perf_counter() - t0) * 1000)
            log.info("ws audio provider=%s audio_s=%.1f chars=%d stt_ms=%d", provider.label,
                     audio_seconds(audio), len(text), timings["stt_ms"])
            await self.send(type="transcript", text=text, stt_ms=timings["stt_ms"], provider=provider.label,
                            audio_seconds=round(audio_seconds(audio), 2))
        else:
            text = str(msg.get("text") or "").strip()
            if not text:
                raise BadMessage("text must not be empty.")
            if len(text) > MAX_TEXT_CHARS:
                raise BadMessage(f"text is longer than {MAX_TEXT_CHARS} characters.")

        await self.send(type="status", stage="thinking")
        t0 = time.perf_counter()
        turn = await run_in_threadpool(chat_turn, self.app, session_id, text)
        timings["llm_ms"] = int((time.perf_counter() - t0) * 1000)
        log.info("ws chat session=%s action=%s in_chars=%d out_chars=%d llm_ms=%d", turn.session_id, turn.action,
                 len(text), len(turn.reply), timings["llm_ms"])
        await self.send(type="reply", text=turn.reply, action=turn.action, session_id=turn.session_id,
                        new_session=turn.created, llm_ms=timings["llm_ms"])

        if speak:
            await self._speak(turn.reply, started, timings)
        timings["total_ms"] = int((time.perf_counter() - started) * 1000)
        await self.send(type="done", timings=timings)

    def _decode_audio_field(self, field) -> bytes:
        if not isinstance(field, str) or not field:
            raise BadMessage("An audio message needs a base64 'data' field.")
        try:
            data = base64.b64decode(field, validate=True)
        except (binascii.Error, ValueError):
            raise BadMessage("The audio 'data' is not valid base64.") from None
        if len(data) > int(self.settings.max_upload_mb * 1024 * 1024):
            raise ApiError(413, "upload_too_large", f"The recording is larger than {self.settings.max_upload_mb:g} MB.")
        return data

    async def _speak(self, reply: str, started: float, timings: dict) -> None:
        """Synthesise the reply sentence by sentence. The text was already delivered, so a voice
        failure is reported as a (non-fatal) error and the turn still ends with 'done'."""
        try:
            provider = await run_in_threadpool(self.services.tts)
            chunks = split_sentences(reply)
            await self.send(type="status", stage="speaking")
            for index, chunk in enumerate(chunks):
                audio, ext = await run_in_threadpool(provider.synthesize, chunk, tts.detect_language(chunk))
                if index == 0:
                    timings["first_audio_ms"] = int((time.perf_counter() - started) * 1000)
                await self.send(type="audio", index=index, last=index == len(chunks) - 1,
                                mime="audio/mpeg" if ext == "mp3" else "audio/wav",
                                data=base64.b64encode(audio).decode("ascii"))
        except WebSocketDisconnect:
            raise
        except Exception as exc:
            described = describe_error(exc)
            if not described:
                raise
            log.warning("%s: %s", *described)
            await self.error(*described)