"""Request and response models. They also generate the Swagger documentation."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000,
                         description="What the user said or typed.",
                         examples=["What is the capital of France?"])
    session_id: str | None = Field(
        None, pattern=r"^[A-Za-z0-9_-]{1,64}$",
        description="Conversation id. Omit it to start a new conversation; send the returned id "
                    "to continue it (the assistant remembers the last messages).",
        examples=["demo-session-1"])

    @field_validator("message")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("message must not be blank")
        return value


class ChatResponse(BaseModel):
    session_id: str = Field(..., description="Use this id in the next request to continue the conversation.")
    reply: str = Field(..., description="The assistant's answer (short, written to be spoken aloud).")
    new_session: bool = Field(..., description="True if this call started a new conversation.")
    messages_in_memory: int = Field(..., description="Messages the assistant currently remembers.")
    model: str = Field(..., description="Which LLM answered.")
    llm_ms: int = Field(..., description="Time the LLM took, in milliseconds.")


class TranscribeResponse(BaseModel):
    text: str = Field(..., description="The recognised speech.")
    language: str
    provider: str = Field(..., description="Which speech-to-text service was used.")
    audio_seconds: float = Field(..., description="Length of the uploaded audio.")
    stt_ms: int = Field(..., description="Time the speech service took, in milliseconds.")
    estimated_cost_usd: float = Field(..., description="Estimated price of this call (0 for free services).")


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000, examples=["Hello! How can I help you today?"],
                      description="Text to speak. Hindi (Devanagari) text is spoken in Hindi automatically.")

    @field_validator("text")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("text must not be blank")
        return value


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class SessionInfo(BaseModel):
    session_id: str
    messages: list[Message]


class ServiceStatus(BaseModel):
    configured: bool = Field(..., description="False if a key is missing; the detail says which.")
    provider: str | None = None
    model: str | None = None
    detail: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    uptime_seconds: int
    active_sessions: int
    llm: ServiceStatus
    stt: ServiceStatus
    tts: ServiceStatus


class ErrorBody(BaseModel):
    code: str = Field(..., examples=["llm_error"])
    message: str
    request_id: str


class ErrorResponse(BaseModel):
    error: ErrorBody