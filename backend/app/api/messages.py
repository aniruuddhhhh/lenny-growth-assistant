"""The chat endpoint — retrieval, grounding short-circuit, provider call, persistence.

Orchestration lives here (the API layer) rather than in `agent/`, which by design
knows nothing about the ORM or HTTP (architecture.md section 2). The flow:

    persist user msg
      → retrieve above floor
          EmptyCorpusError  -> 409 EMPTY_CORPUS      (no model call)
          nothing above floor -> persist honest decline, 200 (no model call)
      → build grounded prompt, call provider
      → map [n] markers to citations, persist assistant msg + citations
"""

from __future__ import annotations

import re
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.base import LLMMessage
from app.agent.prompt import DECLINE_TEXT, build_system_message
from app.agent.router import effective_provider, get_provider
from app.agent.tools import build_default_registry
from app.api.deps import get_db
from app.api.schemas import ChatResponse, MessageCreate, MessageList
from app.api.serialize import message_to_out
from app.config import settings
from app.db.models import Artifact, ChatSession, Citation, Message
from app.errors import AppError
from app.retrieval import search as search_mod
from app.skills import ship30
from app.skills.artifact import create_artifact

log = structlog.get_logger()

router = APIRouter(prefix="/api/sessions", tags=["messages"])

_HISTORY_TURN_LIMIT = 10
_MARKER_RE = re.compile(r"\[(\d{1,2})\]")


def _get_session_or_404(db: Session, session_id: UUID) -> ChatSession:
    obj = db.get(ChatSession, session_id)
    if obj is None:
        raise AppError("SESSION_NOT_FOUND", detail=str(session_id))
    return obj


def _history(db: Session, session_id: UUID) -> list[LLMMessage]:
    rows = db.scalars(
        select(Message)
        .where(Message.session_id == session_id, Message.role.in_(("user", "assistant")))
        .order_by(Message.created_at.desc())
        .limit(_HISTORY_TURN_LIMIT)
    ).all()
    return [LLMMessage(role=m.role, content=m.content) for m in reversed(rows)]


def _persist_assistant(
    db: Session,
    session: ChatSession,
    content: str,
    *,
    provider: str,
    model: str,
    latency_ms: int,
    token_count: int | None,
    citations: list[tuple[int, str, float]],  # (rank, chunk_id, score)
) -> Message:
    msg = Message(
        session_id=session.id,
        role="assistant",
        content=content,
        provider=provider,
        model=model,
        latency_ms=latency_ms,
        token_count=token_count,
    )
    db.add(msg)
    db.flush()
    for rank, chunk_id, score in citations:
        db.add(Citation(message_id=msg.id, chunk_id=UUID(chunk_id), rank=rank, score=score))
    session.provider = session.provider or provider
    session.model = session.model or model
    db.commit()
    db.refresh(msg)
    return msg


def _essay_turn(
    db: Session, session: ChatSession, topic: str, chunks: list
) -> ChatResponse:
    """Staged Ship 30 essay -> a markdown artifact, deterministically (Phase 7
    ruling: the artifact never depends on the model emitting a tool call). The
    assistant message is a one-line pointer; the essay lives in the artifact and
    the retrieved chunks are attached as citations, same as a normal answer."""
    provider = get_provider()
    essay = ship30.generate_essay(provider, question=topic, chunks=chunks)

    art = create_artifact(
        db,
        session_id=session.id,
        type="markdown",
        title=essay.title,
        content=essay.markdown,
    )
    msg = _persist_assistant(
        db, session, essay.reply_text,
        provider=provider.name, model=provider.model,
        latency_ms=essay.total_latency_ms, token_count=essay.completion_tokens,
        citations=[(c.rank, c.chunk_id, c.score) for c in chunks],
    )
    art.message_id = msg.id
    db.commit()
    db.refresh(msg)

    log.info(
        "artifact.render",
        session_id=str(session.id),
        message_id=str(msg.id),
        type="markdown",
        kind="ship30",
        bytes=len(essay.markdown),
        word_count=essay.word_count,
        violations=essay.violations,
    )
    return ChatResponse(message=message_to_out(db, msg), grounded=True)


@router.get("/{session_id}/messages", response_model=MessageList)
def list_messages(session_id: UUID, db: Session = Depends(get_db)) -> MessageList:
    _get_session_or_404(db, session_id)
    rows = db.scalars(
        select(Message).where(Message.session_id == session_id).order_by(Message.created_at)
    ).all()
    return MessageList(messages=[message_to_out(db, m) for m in rows])


@router.post("/{session_id}/messages", response_model=ChatResponse)
def post_message(
    session_id: UUID, body: MessageCreate, db: Session = Depends(get_db)
) -> ChatResponse:
    session = _get_session_or_404(db, session_id)
    question = body.content.strip()

    history = _history(db, session_id)
    db.add(Message(session_id=session.id, role="user", content=question))
    db.commit()

    provider_name = effective_provider()
    model_name = settings.anthropic_model if provider_name == "claude" else settings.ollama_model

    # ---- Ship 30 essay skill routes here (SPEC.md §8). Detection is keyword-only
    # and happens before retrieval so a deictic request ("an essay about that")
    # can be retrieved against the topic discussed earlier in the session. ----
    is_essay = ship30.looks_like_essay_request(question)
    retrieval_query = ship30.essay_topic_query(question, history) if is_essay else question
    retrieval_k = ship30.ESSAY_TOP_K if is_essay else None

    # ---- retrieval + hard grounding short-circuit (SPEC.md section 7) ----
    # search_above_floor emits the canonical `retrieval.query` log line.
    try:
        chunks = search_mod.search_above_floor(db, retrieval_query, retrieval_k)
    except search_mod.EmptyCorpusError as exc:
        raise AppError("EMPTY_CORPUS", detail=str(exc)) from exc

    if not chunks:
        msg = _persist_assistant(
            db, session, DECLINE_TEXT,
            provider=provider_name, model=model_name,
            latency_ms=0, token_count=None, citations=[],
        )
        log.info("chat.decline", session_id=str(session_id), reason="no_relevant_context")
        return ChatResponse(message=message_to_out(db, msg), grounded=True)

    if is_essay:
        if len(chunks) < ship30.ESSAY_MIN_CHUNKS:
            msg = _persist_assistant(
                db, session, ship30.THIN_COVERAGE_TEXT,
                provider=provider_name, model=model_name,
                latency_ms=0, token_count=None,
                citations=[(c.rank, c.chunk_id, c.score) for c in chunks],
            )
            log.info(
                "skill.ship30.declined",
                session_id=str(session_id),
                reason="thin_coverage",
                chunks=len(chunks),
            )
            return ChatResponse(message=message_to_out(db, msg), grounded=True)
        return _essay_turn(db, session, retrieval_query, chunks)

    # ---- grounded answer via the configured provider ----
    provider = get_provider()
    registry = build_default_registry(db, session.id)
    llm_messages = [
        LLMMessage(
            role="system",
            content=build_system_message(
                chunks, artifacts_enabled="emit_artifact" in registry
            ),
        ),
        *history,
        LLMMessage(role="user", content=question),
    ]
    result = provider.run(llm_messages, registry)

    if not result.content:
        raise AppError("MODEL_TIMEOUT", detail="provider returned an empty response")

    # ---- map [n] markers -> citations, with a fallback so answers stay traceable ----
    by_rank = {c.rank: c for c in chunks}
    cited_ranks = sorted({int(m) for m in _MARKER_RE.findall(result.content) if int(m) in by_rank})
    if cited_ranks:
        citations_source = "markers"
        picked = [by_rank[r] for r in cited_ranks]
    else:
        citations_source = "fallback"
        picked = list(chunks)  # the model's only permitted sources for this turn
    citation_tuples = [(c.rank, c.chunk_id, c.score) for c in picked]

    msg = _persist_assistant(
        db, session, result.content,
        provider=result.provider, model=result.model,
        latency_ms=result.latency_ms, token_count=result.completion_tokens,
        citations=citation_tuples,
    )

    # ---- link any artifact the turn emitted to this message (SPEC.md §6) ----
    if registry.artifacts_emitted:
        ids = [UUID(a) for a in registry.artifacts_emitted]
        for art in db.scalars(select(Artifact).where(Artifact.id.in_(ids))).all():
            art.message_id = msg.id
        db.commit()
        db.refresh(msg)
        log.info("artifact.render", session_id=str(session_id), message_id=str(msg.id), count=len(ids))

    log.info(
        "chat.answer",
        session_id=str(session_id),
        message_id=str(msg.id),
        citations=len(citation_tuples),
        citations_source=citations_source,
        tool_calls=result.tool_calls_made,
        latency_ms=result.latency_ms,
        artifacts=len(registry.artifacts_emitted),
    )
    return ChatResponse(message=message_to_out(db, msg), grounded=True)
