"""Turn ORM rows into response models, resolving citation metadata."""

from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import CitationOut, MessageOut
from app.db.models import Artifact, Chunk, Citation, Message, Transcript

_MARKER_RE = re.compile(r"\[(\d{1,2})\]")


def _citations_for(db: Session, message_id) -> list[CitationOut]:
    rows = db.execute(
        select(Citation, Chunk, Transcript)
        .join(Chunk, Citation.chunk_id == Chunk.id)
        .join(Transcript, Chunk.transcript_id == Transcript.id)
        .where(Citation.message_id == message_id)
        .order_by(Citation.rank)
    ).all()
    return [
        CitationOut(
            rank=cit.rank,
            score=cit.score,
            chunk_id=chunk.id,
            episode_slug=transcript.episode_slug,
            title=transcript.title,
            guest=transcript.guest,
            source_url=transcript.source_url,
            chunk_index=chunk.chunk_index,
            content=chunk.content,
        )
        for cit, chunk, transcript in rows
    ]


def _citations_source(content: str, citations: list[CitationOut]) -> str | None:
    """Derived on read, so no column is needed: if the answer text carries [n]
    markers that line up with attached citations, the model cited its sources
    ("Sources cited"); if citations are attached but the text has no matching
    marker, they are the chunks the model was given but didn't explicitly point
    at ("Sources consulted"). See messages.py for where the distinction is made."""
    if not citations:
        return None
    ranks = {c.rank for c in citations if c.rank is not None}
    referenced = {int(m) for m in _MARKER_RE.findall(content)}
    return "markers" if ranks & referenced else "fallback"


def message_to_out(db: Session, message: Message) -> MessageOut:
    out = MessageOut.model_validate(message)
    out.citations = _citations_for(db, message.id)
    out.citations_source = _citations_source(out.content, out.citations)
    out.artifact_id = db.scalar(
        select(Artifact.id)
        .where(Artifact.message_id == message.id)
        .order_by(Artifact.created_at)
        .limit(1)
    )
    return out
