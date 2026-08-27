"""FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.errors import AppError


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    except OperationalError as exc:
        raise AppError("DB_UNAVAILABLE", detail=str(exc.orig) if exc.orig else str(exc)) from exc
    finally:
        db.close()
