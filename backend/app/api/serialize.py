"""Turn ORM rows into response models, resolving citation metadata."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import CitationOut, MessageOut
from app.db.models import Chunk, Citation, Message, Transcript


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
            source_url=transcript.source_url,
            chunk_index=chunk.chunk_index,
        )
        for cit, chunk, transcript in rows
    ]


def message_to_out(db: Session, message: Message) -> MessageOut:
    out = MessageOut.model_validate(message)
    out.citations = _citations_for(db, message.id)
    return out
