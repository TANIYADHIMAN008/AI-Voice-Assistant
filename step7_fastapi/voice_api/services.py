"""The agent logic behind the endpoints: sessions (memory) and the speech / LLM services."""

from __future__ import annotations

import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

import llm
import providers
import stt
import tts

from .config import Settings
from .errors import ApiError


# --------------------------------------------------------------------------- #
# Conversation memory per session
# --------------------------------------------------------------------------- #
class SessionConversation(llm.Conversation):
    """Step 5's memory, plus a read-only view of what is remembered."""

    def history(self) -> list[dict]:
        return [dict(m) for m in self._history]


@dataclass
class Session:
    id: str
    conversation: SessionConversation
    lock: threading.Lock = field(default_factory=threading.Lock)  # one request at a time per session
    created: float = 0.0
    last_used: float = 0.0


class SessionStore:
    """In-memory sessions. Idle ones expire; the oldest are dropped when the store is full.
    (A restart forgets everything. Use Redis or a database if you need persistence.)"""

    def __init__(self, ttl_seconds: int, max_sessions: int,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl, self.max_sessions, self._clock = ttl_seconds, max_sessions, clock
        self._items: OrderedDict[str, Session] = OrderedDict()
        self._lock = threading.Lock()

    def _purge(self) -> None:
        now = self._clock()
        for sid in [s for s, item in self._items.items() if now - item.last_used > self.ttl]:
            del self._items[sid]

    def get_or_create(self, session_id: str | None, history: int) -> tuple[Session, bool]:
        with self._lock:
            self._purge()
            if session_id and session_id in self._items:
                session = self._items[session_id]
                session.last_used = self._clock()
                self._items.move_to_end(session_id)
                return session, False
            while len(self._items) >= self.max_sessions:
                self._items.popitem(last=False)          # drop the least recently used
            now = self._clock()
            session = Session(session_id or uuid.uuid4().hex[:16], SessionConversation(history),
                              created=now, last_used=now)
            self._items[session.id] = session
            return session, True

    def get(self, session_id: str) -> Session | None:
        with self._lock:
            self._purge()
            return self._items.get(session_id)

    def delete(self, session_id: str) -> bool:
        with self._lock:
            return self._items.pop(session_id, None) is not None

    def __len__(self) -> int:
        with self._lock:
            self._purge()
            return len(self._items)


# --------------------------------------------------------------------------- #
# Services (LLM, STT, TTS), created on first use
# --------------------------------------------------------------------------- #
class Services:
    """Builds the providers lazily, so the API (and its /docs page) starts even if a
    key is missing; only the endpoint that needs that key answers 503."""

    def __init__(self, settings: Settings, llm_client=None, stt_providers: dict | None = None,
                 tts_provider=None, clock: Callable[[], float] = time.monotonic) -> None:
        self.settings = settings
        self.sessions = SessionStore(settings.session_ttl_seconds, settings.max_sessions, clock)
        self._llm, self._stt, self._tts = llm_client, dict(stt_providers or {}), tts_provider
        self._lock = threading.Lock()
        self.started = time.monotonic()

    # -- LLM -------------------------------------------------------------------
    def llm(self):
        with self._lock:
            if self._llm is None:
                try:
                    cfg = llm.load_settings(self.settings.llm_provider, self.settings.llm_model)
                    self._llm = llm.make_client(cfg, max_tokens=self.settings.max_tokens)
                    self._llm_model = f"{cfg.provider}/{cfg.model}"
                except llm.LLMError as exc:
                    raise ApiError(503, "llm_not_configured", str(exc)) from exc
            return self._llm

    def llm_status(self) -> dict:
        if self._llm is not None:
            return {"configured": True, "provider": self.settings.llm_provider or "custom",
                    "model": self.settings.llm_model}
        try:
            cfg = llm.load_settings(self.settings.llm_provider, self.settings.llm_model)
            return {"configured": True, "provider": cfg.provider, "model": cfg.model}
        except llm.LLMError as exc:
            return {"configured": False, "detail": str(exc)}

    def model_name(self) -> str:
        return getattr(self, "_llm_model", None) or self.settings.llm_model or "unknown"

    def system_prompt(self) -> str:
        return llm.build_system_prompt(llm.DEFAULT_SYSTEM_PROMPT, self.settings.assistant_name, datetime.now())

    # -- speech-to-text ----------------------------------------------------------
    def stt(self, name: str | None = None):
        requested = name or self.settings.stt_provider
        with self._lock:
            if requested in self._stt:                 # injected, or already built
                return self._stt[requested]
            resolved = providers.default_stt_name() if requested == "auto" else requested
            if resolved not in self._stt:
                try:
                    self._stt[resolved] = providers.make_stt(resolved)
                except stt.STTError as exc:
                    raise ApiError(503, "stt_not_configured", str(exc)) from exc
            return self._stt[resolved]

    def stt_status(self) -> dict:
        name = self.settings.stt_provider
        if name in self._stt:
            return {"configured": True, "provider": name}
        try:
            resolved = providers.default_stt_name() if name == "auto" else name
            providers.make_stt(resolved)
            return {"configured": True, "provider": resolved}
        except stt.STTError as exc:
            return {"configured": False, "provider": name, "detail": str(exc)}

    # -- text-to-speech ----------------------------------------------------------
    def tts(self):
        with self._lock:
            if self._tts is None:
                try:
                    self._tts = providers.make_tts(self.settings.tts_provider)
                except tts.TTSError as exc:
                    raise ApiError(503, "tts_not_configured", str(exc)) from exc
            return self._tts

    def tts_status(self) -> dict:
        if self._tts is not None:
            return {"configured": True, "provider": getattr(self._tts, "name", "custom")}
        name = self.settings.tts_provider
        try:
            resolved = providers.default_tts_name() if name == "auto" else name
            if resolved == "elevenlabs":
                providers.make_tts(resolved)          # only checks the key; no network call
            return {"configured": True, "provider": resolved}
        except tts.TTSError as exc:
            return {"configured": False, "provider": name, "detail": str(exc)}