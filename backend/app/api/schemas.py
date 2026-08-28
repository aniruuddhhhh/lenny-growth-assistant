"""Pydantic request/response models. No bare dicts on the API surface (SPEC.md section 6)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


# ---- sessions ----
class SessionCreate(BaseModel):
    title: str | None = None


class SessionOut(BaseModel):
    id: UUID
    title: str | None
    provider: str | None
    model: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class SessionList(BaseModel):
    sessions: list[SessionOut]


# ---- messages ----
class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=8000)


class CitationOut(BaseModel):
    rank: int | None
    score: float | None
    chunk_id: UUID
    episode_slug: str
    title: str
    guest: str | None
    source_url: str | None
    chunk_index: int
    content: str  # the passage excerpt — the UI shows this when a citation group is expanded


class MessageOut(BaseModel):
    id: UUID
    session_id: UUID
    role: str
    content: str
    provider: str | None
    model: str | None
    latency_ms: int | None
    token_count: int | None
    created_at: datetime
    artifact_id: UUID | None = None  # set when the turn emitted an artifact (SPEC.md §6)
    citations: list[CitationOut] = []
    # "markers"  -> the answer contains [n] markers pointing at these chunks; label them "Sources cited"
    # "fallback" -> the model emitted no usable markers; these are the chunks it was given. Label "Sources consulted"
    # None       -> no citations (user message, or an honest decline)
    citations_source: str | None = None

    model_config = {"from_attributes": True}


class MessageList(BaseModel):
    messages: list[MessageOut]


class ChatResponse(BaseModel):
    message: MessageOut
    grounded: bool  # True if the answer cites at least one chunk OR is an explicit decline


class SessionDetail(SessionOut):
    messages: list[MessageOut] = []


# ---- artifacts ----
class ArtifactOut(BaseModel):
    id: UUID
    session_id: UUID
    message_id: UUID | None
    type: str  # 'markdown' | 'html'
    title: str | None
    content: str
    created_at: datetime

    model_config = {"from_attributes": True}
