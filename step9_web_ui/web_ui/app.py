"""The whole thing: step 8's API (which builds on step 7's) + WebSocket + the web page.

Run:   uvicorn web_ui.app:app --port 8000        then open  http://localhost:8000
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, WebSocket
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

import web_ui  # noqa: F401  (puts step8_n8n and step7_api on the import path)
import n8n_api.app as step8
from n8n_api.n8n_client import N8nClient

from . import __version__
from .ws import Connection

STATIC_DIR = Path(__file__).parent / "static"
MAX_RECORDING_SECONDS = 30


def create_app(*args, **kwargs) -> FastAPI:
    """Same arguments as step 8's create_app (settings, services, n8n, n8n_settings, load_env)."""
    app = step8.create_app(*args, **kwargs)
    app.version = __version__

    @app.websocket("/ws")
    async def ws_endpoint(websocket: WebSocket) -> None:
        await Connection(websocket, app).run()

    @app.get("/ui-config", tags=["system"], summary="What the web page needs to know (no secrets)")
    def ui_config() -> dict:
        services, n8n = app.state.services, app.state.n8n
        chat = {"engine": "n8n", "configured": True} if n8n else {"engine": "direct", **services.llm_status()}
        return {"version": __version__, "auth_required": bool(app.state.settings.access_key),
                "chat": chat, "stt": services.stt_status(), "tts": services.tts_status(),
                "max_recording_seconds": MAX_RECORDING_SECONDS, "languages": ["en", "hi"]}

    @app.get("/", include_in_schema=False)
    def index() -> RedirectResponse:
        return RedirectResponse("/app/")

    app.mount("/app", StaticFiles(directory=STATIC_DIR, html=True), name="ui")
    app.openapi_schema = None
    return app


app = create_app()