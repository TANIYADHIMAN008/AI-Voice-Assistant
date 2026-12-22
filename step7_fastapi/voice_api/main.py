"""The FastAPI application.

Run:   uvicorn voice_api.main:app --reload --port 8000
Docs:  http://localhost:8000/docs   (Swagger UI)     http://localhost:8000/redoc
"""

from __future__ import annotations

import logging
import secrets
import time
import uuid
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, Request, Response, Security, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import APIKeyHeader

import providers
import tts

from . import __version__
from .audio import audio_seconds, decode_audio
from .config import Settings
from .errors import ApiError, register_error_handlers
from .logging_setup import LOGGER_NAME, request_id_var, setup_logging
from .schemas import (ChatRequest, ChatResponse, ErrorResponse, HealthResponse, Message,
                      SessionInfo, SpeakRequest, TranscribeResponse)
from .services import Services

log = logging.getLogger(LOGGER_NAME)

DESCRIPTION = """
Backend of the **voice assistant**. The browser (Step 9) or the n8n workflow (Step 8) talks to this
service over HTTP, so the agent logic no longer lives in a command-line script.

| Endpoint | What it does |
|---|---|
| `POST /transcribe` | audio file -> text (speech-to-text) |
| `POST /chat` | text -> assistant reply, with conversation memory per `session_id` |
| `POST /speak` | text -> audio (text-to-speech) |
| `GET/DELETE /sessions/{id}` | see or forget a conversation |
| `GET /health` | service status and which providers are configured |

Every error uses the same JSON shape: `{"error": {"code", "message", "request_id"}}`.
If `API_ACCESS_KEY` is set on the server, send it in the `X-API-Key` header (the **Authorize** button above).
"""

TAGS = [
    {"name": "assistant", "description": "Talk to the assistant."},
    {"name": "sessions", "description": "Conversation memory."},
    {"name": "system", "description": "Status."},
]


def _errors(*codes: int) -> dict:
    names = {401: "Missing or wrong X-API-Key", 413: "Upload too large", 415: "Not readable audio",
             422: "Invalid input / no speech recognised", 404: "Unknown session",
             502: "The LLM / speech service failed", 503: "A key is missing on the server"}
    return {c: {"model": ErrorResponse, "description": names[c]} for c in codes}


def _read_limited(upload: UploadFile, max_bytes: int) -> bytes:
    data = upload.file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ApiError(413, "upload_too_large", f"The file is larger than {max_bytes // (1024 * 1024)} MB.")
    if not data:
        raise ApiError(400, "empty_upload", "The uploaded file is empty.")
    return data


def create_app(settings: Settings | None = None, services: Services | None = None,
               load_env: bool = True) -> FastAPI:
    if load_env:
        providers.load_env()                          # read the .env file
    settings = settings or Settings.from_env()
    setup_logging(settings.log_level, settings.log_format)
    services = services or Services(settings)

    app = FastAPI(title="Voice Assistant API", version=__version__, description=DESCRIPTION,
                  openapi_tags=TAGS)
    app.state.settings, app.state.services = settings, services

    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins),
                       allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Request-ID"])

    # ---- request id + access log ------------------------------------------------
    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:8]
        request.state.request_id = request_id
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.exception("%s %s -> unhandled error", request.method, request.url.path)
            raise
        else:
            ms = (time.perf_counter() - started) * 1000
            response.headers["X-Request-ID"] = request_id
            log.info("%s %s -> %d (%.0f ms)", request.method, request.url.path, response.status_code, ms)
            return response
        finally:
            request_id_var.reset(token)

    register_error_handlers(app)

    # ---- optional access key ----------------------------------------------------
    api_key = APIKeyHeader(name="X-API-Key", auto_error=False,
                           description="Only needed if the server sets API_ACCESS_KEY.")

    def require_key(key: str | None = Security(api_key)) -> None:
        if settings.access_key and not (key and secrets.compare_digest(key, settings.access_key)):
            raise ApiError(401, "unauthorized", "Missing or invalid X-API-Key header.")

    protected = [Depends(require_key)]
    max_bytes = int(settings.max_upload_mb * 1024 * 1024)

    # ---- endpoints ---------------------------------------------------------------
    @app.get("/health", response_model=HealthResponse, tags=["system"], summary="Service status")
    def health() -> HealthResponse:
        """Always open (no key needed). Shows which providers are configured, without calling them."""
        return HealthResponse(
            version=__version__, uptime_seconds=int(time.monotonic() - services.started),
            active_sessions=len(services.sessions), llm=services.llm_status(),
            stt=services.stt_status(), tts=services.tts_status())

    @app.post("/chat", response_model=ChatResponse, tags=["assistant"], dependencies=protected,
              responses=_errors(401, 422, 502, 503), summary="Send a message, get the assistant's reply")
    def chat(body: ChatRequest) -> ChatResponse:
        """Sends `message` to the LLM together with the remembered conversation.

        Omit `session_id` to start a new conversation, then reuse the returned id for follow-up questions.
        """
        client = services.llm()
        session, created = services.sessions.get_or_create(body.session_id, settings.history_messages)
        with session.lock:                                  # two requests in one session never interleave
            messages = session.conversation.messages_for(body.message)
            started = time.perf_counter()
            reply = client.reply(messages, services.system_prompt())
            llm_ms = int((time.perf_counter() - started) * 1000)
            session.conversation.add_exchange(body.message, reply)   # remembered only after success
            remembered = len(session.conversation)
        log.info("chat session=%s new=%s in_chars=%d out_chars=%d llm_ms=%d",
                 session.id, created, len(body.message), len(reply), llm_ms)
        return ChatResponse(session_id=session.id, reply=reply, new_session=created,
                            messages_in_memory=remembered, model=services.model_name(), llm_ms=llm_ms)

    @app.post("/transcribe", response_model=TranscribeResponse, tags=["assistant"], dependencies=protected,
              responses=_errors(401, 413, 415, 422, 502, 503), summary="Speech to text")
    def transcribe(
        file: UploadFile = File(..., description="Audio file. WAV works everywhere; mp3, webm, ogg, m4a "
                                                 "need ffmpeg on the server."),
        language: Literal["en", "hi"] = Form("en", description="Language spoken in the audio."),
        provider: Literal["auto", "google", "openai", "deepgram"] | None = Form(
            None, description="Override the server's default speech service (handy for comparing them)."),
    ) -> TranscribeResponse:
        data = _read_limited(file, max_bytes)
        audio = decode_audio(data)
        service = services.stt(provider)
        started = time.perf_counter()
        text = service.transcribe(audio, language)
        stt_ms = int((time.perf_counter() - started) * 1000)
        seconds = audio_seconds(audio)
        log.info("transcribe provider=%s lang=%s audio_s=%.1f chars=%d stt_ms=%d",
                 service.label, language, seconds, len(text), stt_ms)
        return TranscribeResponse(text=text, language=language, provider=service.label,
                                  audio_seconds=round(seconds, 2), stt_ms=stt_ms,
                                  estimated_cost_usd=round(seconds / 60 * service.price_per_min, 6))

    @app.post("/speak", tags=["assistant"], dependencies=protected,
              responses={200: {"content": {"audio/mpeg": {}, "audio/wav": {}}, "description": "The spoken audio"},
                         **_errors(401, 422, 502, 503)},
              summary="Text to speech")
    def speak(body: SpeakRequest) -> Response:
        """Returns the audio file itself (`audio/mpeg` or `audio/wav`), ready to play."""
        service = services.tts()
        started = time.perf_counter()
        audio, ext = service.synthesize(body.text, tts.detect_language(body.text))
        log.info("speak provider=%s chars=%d tts_ms=%d", service.label, len(body.text),
                 int((time.perf_counter() - started) * 1000))
        return Response(content=audio, media_type="audio/mpeg" if ext == "mp3" else "audio/wav",
                        headers={"X-TTS-Provider": service.label})

    @app.get("/sessions/{session_id}", response_model=SessionInfo, tags=["sessions"], dependencies=protected,
             responses=_errors(401, 404), summary="What the assistant remembers")
    def get_session(session_id: str) -> SessionInfo:
        session = services.sessions.get(session_id)
        if session is None:
            raise ApiError(404, "session_not_found", f"No conversation with id '{session_id}'.")
        return SessionInfo(session_id=session.id,
                           messages=[Message(**m) for m in session.conversation.history()])

    @app.delete("/sessions/{session_id}", status_code=204, tags=["sessions"], dependencies=protected,
                responses=_errors(401, 404), summary="Forget a conversation")
    def delete_session(session_id: str) -> Response:
        if not services.sessions.delete(session_id):
            raise ApiError(404, "session_not_found", f"No conversation with id '{session_id}'.")
        return Response(status_code=204)

    return app


app = create_app()