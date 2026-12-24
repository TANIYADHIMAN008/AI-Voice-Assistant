"""Talks to the n8n webhook.

The FastAPI service POSTs this JSON to the workflow's Webhook node:

    {"session_id": "abc", "message": "What is the weather in Mumbai?",
     "history": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}]}

and the workflow answers (through its "Respond to Webhook" node) with:

    {"reply": "It is 31 degrees in Mumbai ...", "action": "get_weather", "session_id": "abc"}

Every failure becomes an N8nError (an ApiError, so step 7's handler turns it into the
standard {"error": {...}} JSON with a helpful message).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

import n8n_api  # noqa: F401  (puts step7_api on the import path)
from voice_api.errors import ApiError
from voice_api.logging_setup import LOGGER_NAME

log = logging.getLogger(LOGGER_NAME)

SECRET_HEADER = "X-Webhook-Secret"     # must match the "Voice API webhook secret" credential in n8n


class N8nError(ApiError):
    """The n8n workflow could not be reached, rejected us, or failed."""


@dataclass
class N8nReply:
    reply: str
    action: str = "none"


class N8nClient:
    def __init__(self, webhook_url: str, secret: str | None = None, timeout: float = 60.0, http=None) -> None:
        self.webhook_url, self.secret, self.timeout = webhook_url, secret, timeout
        self._http = http or requests

    @property
    def origin(self) -> str:
        parsed = urlparse(self.webhook_url)
        return f"{parsed.scheme}://{parsed.netloc}"

    def chat(self, session_id: str, message: str, history: list[dict]) -> N8nReply:
        headers = {"Content-Type": "application/json"}
        if self.secret:
            headers[SECRET_HEADER] = self.secret
        payload = {"session_id": session_id, "message": message, "history": history}

        try:
            resp = self._http.post(self.webhook_url, json=payload, headers=headers, timeout=self.timeout)
        except requests.ConnectionError as exc:                       # checked first: ConnectTimeout is both
            raise N8nError(502, "n8n_unreachable",
                           f"Cannot reach n8n at {self.origin}. Is it running (docker compose up -d)?") from exc
        except requests.Timeout as exc:
            raise N8nError(504, "n8n_timeout",
                           f"The n8n workflow did not answer within {self.timeout:.0f} seconds.") from exc
        except requests.RequestException as exc:
            raise N8nError(502, "n8n_unreachable", f"Request to n8n failed: {exc}") from exc

        code = resp.status_code
        if code in (401, 403):
            raise N8nError(502, "n8n_auth_failed",
                           "n8n rejected the webhook secret. N8N_WEBHOOK_SECRET must equal the value of the "
                           "'Voice API webhook secret' credential in n8n.")
        if code == 404:
            raise N8nError(502, "n8n_webhook_not_found", "n8n has no webhook at that URL. " + self._hint(resp))
        if code >= 500:
            raise N8nError(502, "n8n_workflow_error",
                           "The n8n workflow failed. Open n8n > Executions to see which node failed.")
        if code >= 400:
            raise N8nError(502, "n8n_error", f"n8n answered HTTP {code}.")

        try:
            data = resp.json()
        except ValueError:
            data = None
        reply = data.get("reply") if isinstance(data, dict) else None
        if not isinstance(reply, str) or not reply.strip():
            raise N8nError(502, "n8n_bad_reply",
                           'The workflow must answer with JSON like {"reply": "...", "action": "..."}.')
        return N8nReply(reply=reply.strip(), action=str(data.get("action") or "none"))

    @staticmethod
    def _hint(resp) -> str:
        try:
            hint = resp.json().get("hint")
        except (ValueError, AttributeError):
            hint = None
        return str(hint) if hint else ("Publish the workflow and use the /webhook/ (production) URL, "
                                       "not /webhook-test/.")

    def status(self) -> dict:
        """Is the n8n server up? (n8n answers /healthz with {"status": "ok"}.)"""
        try:
            ok = self._http.get(f"{self.origin}/healthz", timeout=3).status_code == 200
            return {"reachable": ok}
        except requests.RequestException as exc:
            return {"reachable": False, "detail": f"{type(exc).__name__}"}