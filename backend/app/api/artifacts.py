"""GET /api/artifacts/{id} — fetch a stored artifact for the viewer (SPEC.md §6).

Artifacts are created only by the agent (`emit_artifact` tool → `skills/artifact`),
never by a direct API call. This endpoint is read-only. Markdown content is
already sanitised at rest (`skills/artifact.sanitize_markdown`); HTML is stored
verbatim and contained at render time by the sandboxed iframe + CSP (design.md §6).
"""

from __future__ import annotations

from uuid import UUID

import structlog
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.schemas import ArtifactOut
from app.db.models import Artifact
from app.errors import AppError

log = structlog.get_logger()

router = APIRouter(prefix="/api/artifacts", tags=["artifacts"])


@router.get("/{artifact_id}", response_model=ArtifactOut)
def get_artifact(artifact_id: UUID, db: Session = Depends(get_db)) -> Artifact:
    art = db.get(Artifact, artifact_id)
    if art is None:
        raise AppError("ARTIFACT_NOT_FOUND", detail=str(artifact_id))
    return art
