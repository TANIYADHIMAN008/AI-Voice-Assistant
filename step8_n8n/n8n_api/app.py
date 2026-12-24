"""The step 7 API with /chat answered by the n8n workflow.

Run:   uvicorn n8n_api.app:app --reload --port 8000

If N8N_WEBHOOK_URL is not set, /chat keeps working exactly as in step 7 (direct LLM call),
so the service never breaks just because n8n is not configured yet.
"""

from __future__ import annotations

import logging
import os
import secrets
import time
from dataclasses import dataclass
from typing import Mapping

from fastapi import Depends, FastAPI, Security
from fastapi.security import APIKeyHeader

import n8n_api  # noqa: F401  (puts step7_api on the import path)
import voice_api.main as step7
from voice_api.config import ConfigError, Settings
from voice_api.errors import ApiError
from voice_api.logging_setup import LOGGER_NAME
from voice_api.schemas import ChatRequest, ChatResponse, ErrorResponse
from voice_api.services import Services

from . import __version__
from .n8n_client import N8nClient

log = logging.getLogger(LOGGER_NAME)


@dataclass(frozen=True)
class N8nSettings:
    webhook_url: str | None = None
    secret: str | None = None
    timeout: float = 60.0

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "N8nSettings":
        env = os.environ if env is None else env
        url = (env.get("N8N_WEBHOOK_URL") or "").strip() or None
        if url and not url.startswith(("http://", "https://")):
            raise ConfigError(f"N8N_WEBHOOK_URL must start with http:// or https://, got '{url}'.")
        raw = (env.get("N8N_TIMEOUT_SECONDS") or "").strip()
        try:
            timeout = float(raw) if raw else 60.0
        except ValueError:
            raise ConfigError(f"N8N_TIMEOUT_SECONDS must be a number, got '{raw}'.") from None
        if timeout <= 0:
            raise ConfigError("N8N_TIMEOUT_SECONDS must be greater than 0.")
        return cls(url, (env.get("N8N_WEBHOOK_SECRET") or "").strip() or None, timeout)


CHAT_ERRORS = {code: {"model": ErrorResponse, "description": text} for code, text in {
    401: "Missing or wrong X-API-Key",
    422: "Invalid input",
    502: "n8n is unreachable, rejected the secret, or the workflow failed",
    504: "The workflow did not answer in time"}.items()}


class N8nChatResponse(ChatResponse):
    """Same as step 7's reply, plus which action the workflow ran."""
    action: str


def create_app(settings: Settings | None = None, services: Services | None = None,
               n8n: N8nClient | None = None, n8n_settings: N8nSettings | None = None,
               load_env: bool = True) -> FastAPI:
    app = step7.create_app(settings, services, load_env=load_env)
    settings, services = app.state.settings, app.state.services
    n8n_settings = n8n_settings or N8nSettings.from_env()
    if n8n is None and n8n_settings.webhook_url:
        n8n = N8nClient(n8n_settings.webhook_url, n8n_settings.secret, n8n_settings.timeout)
    app.state.n8n = n8n
    app.version = __version__

    api_key = APIKeyHeader(name="X-API-Key", auto_error=False,
                           description="Only needed if the server sets API_ACCESS_KEY.")

    def require_key(key: str | None = Security(api_key)) -> None:
        if settings.access_key and not (key and secrets.compare_digest(key, settings.access_key)):
            raise ApiError(401, "unauthorized", "Missing or invalid X-API-Key header.")

    if n8n is not None:
        if "/webhook-test/" in n8n.webhook_url:
            log.warning("N8N_WEBHOOK_URL is a TEST url: it only works while the workflow editor is "
                        "listening. Use the /webhook/ (production) URL after publishing the workflow.")
        # Replace step 7's /chat with the n8n-backed one (same path, same request body).
        app.router.routes = [r for r in app.router.routes if getattr(r, "path", None) != "/chat"]

        @app.post("/chat", response_model=N8nChatResponse, tags=["assistant"], dependencies=[Depends(require_key)],
                  responses=CHAT_ERRORS,
                  summary="Send a message to the n8n workflow, get the assistant's reply")
        def chat(body: ChatRequest) -> N8nChatResponse:
            """Forwards the message and the remembered conversation to the n8n webhook.

            The workflow asks the LLM what to do, runs actions (weather lookup, Slack message ...),
            logs the turn, and returns the reply text. `action` tells which action ran.
            """
            session, created = services.sessions.get_or_create(body.session_id, settings.history_messages)
            with session.lock:
                started = time.perf_counter()
                result = n8n.chat(session.id, body.message, session.conversation.history())
                n8n_ms = int((time.perf_counter() - started) * 1000)
                session.conversation.add_exchange(body.message, result.reply)   # remembered only after success
                remembered = len(session.conversation)
            log.info("chat(n8n) session=%s new=%s action=%s in_chars=%d out_chars=%d n8n_ms=%d",
                     session.id, created, result.action, len(body.message), len(result.reply), n8n_ms)
            return N8nChatResponse(session_id=session.id, reply=result.reply, new_session=created,
                                   messages_in_memory=remembered, model="n8n workflow", llm_ms=n8n_ms,
                                   action=result.action)

    @app.get("/n8n/status", tags=["system"], dependencies=[Depends(require_key)], summary="Is n8n configured and up?")
    def n8n_status() -> dict:
        if n8n is None:
            return {"configured": False, "detail": "N8N_WEBHOOK_URL is not set: /chat calls the LLM directly."}
        return {"configured": True, "n8n": n8n.origin, **n8n.status()}

    app.openapi_schema = None            # rebuild the Swagger schema with the new routes
    return app


app = create_app()