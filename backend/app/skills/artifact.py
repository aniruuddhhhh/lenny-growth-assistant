"""skills/artifact.py — emit a markdown or html artifact and persist it.

SPEC.md §8/§9. The frontend fetches the stored content by id and renders it:
markdown through `react-markdown` + `rehype-sanitize`, html inside a sandboxed
iframe with an injected CSP (design.md §6).

Two layers of defence for markdown: sanitised here so the database never holds
hostile markup, and again on render. HTML artifacts are stored verbatim — the
iframe sandbox (opaque origin, no `allow-same-origin`) plus the injected CSP is
their containment boundary, and stripping the markup would also break the
legitimate inline scripts the sandbox exists to run safely.
"""

from __future__ import annotations

import nh3
from sqlalchemy.orm import Session

from app.db.models import Artifact

ARTIFACT_TYPES = ("markdown", "html")
MAX_ARTIFACT_CHARS = 100_000


def sanitize_markdown(content: str) -> str:
    """Drop every HTML tag, keep the text. Markdown syntax is plain text and
    passes through untouched; an embedded ``<script>`` / ``<iframe>`` / ``on*``
    handler is removed at rest."""
    return nh3.clean(content, tags=set(), attributes={})


def create_artifact(
    db: Session,
    *,
    session_id,
    type: str,
    content: str,
    title: str | None = None,
) -> Artifact:
    if type not in ARTIFACT_TYPES:
        raise ValueError(
            f"artifact type must be one of {ARTIFACT_TYPES}, got {type!r}"
        )
    if not content or not content.strip():
        raise ValueError("artifact content is empty")

    body = content[:MAX_ARTIFACT_CHARS]
    if type == "markdown":
        body = sanitize_markdown(body)

    art = Artifact(
        session_id=session_id,
        type=type,
        title=(title.strip() if title and title.strip() else None),
        content=body,
    )
    db.add(art)
    db.flush()
    return art
