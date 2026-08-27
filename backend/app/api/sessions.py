"""Session CRUD (SPEC.md section 6)."""

from __future__ import annotations

from uuid import UUID

import structlog
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.schemas import (
    SessionCreate,
    SessionDetail,
    SessionList,
    SessionOut,
)
from app.api.serialize import message_to_out
from app.db.models import ChatSession, Message
from app.errors import AppError

log = structlog.get_logger()

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


def _get_session_or_404(db: Session, session_id: UUID) -> ChatSession:
    obj = db.get(ChatSession, session_id)
    if obj is None:
        raise AppError("SESSION_NOT_FOUND", detail=str(session_id))
    return obj


@router.post("", response_model=SessionOut, status_code=201)
def create_session(body: SessionCreate, db: Session = Depends(get_db)) -> ChatSession:
    obj = ChatSession(title=body.title)
    db.add(obj)
    db.commit()
    db.refresh(obj)
    log.info("session.create", session_id=str(obj.id))
    return obj


@router.get("", response_model=SessionList)
def list_sessions(db: Session = Depends(get_db)) -> SessionList:
    rows = db.scalars(select(ChatSession).order_by(ChatSession.created_at.desc())).all()
    return SessionList(sessions=[SessionOut.model_validate(r) for r in rows])


@router.get("/{session_id}", response_model=SessionDetail)
def get_session(session_id: UUID, db: Session = Depends(get_db)) -> SessionDetail:
    obj = _get_session_or_404(db, session_id)
    msgs = db.scalars(
        select(Message).where(Message.session_id == session_id).order_by(Message.created_at)
    ).all()
    detail = SessionDetail.model_validate(obj)
    detail.messages = [message_to_out(db, m) for m in msgs]
    return detail


@router.delete("/{session_id}", status_code=204)
def delete_session(session_id: UUID, db: Session = Depends(get_db)) -> None:
    obj = _get_session_or_404(db, session_id)
    db.delete(obj)
    db.commit()
    log.info("session.delete", session_id=str(session_id))
