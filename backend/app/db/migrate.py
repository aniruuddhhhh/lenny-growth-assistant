"""Run Alembic migrations to head.

Used by the ingest CLI and by API startup (`main.py` lifespan). Running them on
API startup means a fresh clone — `docker compose up` before any ingest — lands
on the honest `EMPTY_CORPUS` path when queried, not a missing-table error.
"""

from __future__ import annotations

from pathlib import Path

import structlog
from alembic import command
from alembic.config import Config

log = structlog.get_logger()

_ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def run_migrations() -> None:
    cfg = Config(str(_ALEMBIC_INI))
    command.upgrade(cfg, "head")
