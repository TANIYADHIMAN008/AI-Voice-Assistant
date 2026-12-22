"""One error format for the whole API.

    {"error": {"code": "no_speech_recognized", "message": "...", "request_id": "ab12cd34"}}

`code` is stable and machine-readable; `message` is for humans. Unexpected
exceptions are logged with a traceback but only a generic message is returned.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

import speech_recognition as sr
import llm
import stt
import tts

from .audio import UnsupportedAudio
from .logging_setup import LOGGER_NAME, request_id_var

log = logging.getLogger(LOGGER_NAME)


class ApiError(Exception):
    """An error with an HTTP status and a stable code."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def error_response(status: int, code: str, message: str, request: Request | None = None) -> JSONResponse:
    request_id = getattr(getattr(request, "state", None), "request_id", None) or request_id_var.get()
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message, "request_id": request_id}},
        headers={"X-Request-ID": request_id},
    )


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError):
        log.warning("%s: %s", exc.code, exc.message)
        return error_response(exc.status, exc.code, exc.message, request)

    @app.exception_handler(llm.LLMError)
    async def _llm_error(request: Request, exc: llm.LLMError):
        # fatal = the server's own LLM setup is wrong (bad key / model); otherwise the upstream had a hiccup
        status, code = (503, "llm_unavailable") if exc.fatal else (502, "llm_error")
        log.error("%s: %s", code, exc)
        return error_response(status, code, str(exc), request)

    @app.exception_handler(stt.STTError)
    async def _stt_error(request: Request, exc: stt.STTError):
        log.error("stt_error: %s", exc)
        return error_response(502, "stt_error", str(exc), request)

    @app.exception_handler(tts.TTSError)
    async def _tts_error(request: Request, exc: tts.TTSError):
        log.error("tts_error: %s", exc)
        return error_response(502, "tts_error", str(exc), request)

    @app.exception_handler(sr.UnknownValueError)
    async def _no_speech(request: Request, exc: sr.UnknownValueError):
        log.info("no speech recognised")
        return error_response(422, "no_speech_recognized", "No speech could be recognised in the audio.", request)

    @app.exception_handler(UnsupportedAudio)
    async def _bad_audio(request: Request, exc: UnsupportedAudio):
        log.warning("unsupported audio: %s", exc)
        return error_response(415, "unsupported_audio", str(exc), request)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'] if p != 'body')}: {e['msg']}" for e in exc.errors())
        log.info("validation failed: %s", problems)
        return error_response(422, "validation_error", problems or "Invalid request.", request)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return error_response(exc.status_code, code, str(exc.detail), request)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        log.exception("unhandled error")
        return error_response(500, "internal_error", "Something went wrong on the server.", request)