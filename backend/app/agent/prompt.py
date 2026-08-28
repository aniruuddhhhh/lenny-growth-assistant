"""Grounding prompt construction (SPEC.md section 7).

The hard no-hallucination rule is enforced in *code* — the orchestrator
short-circuits to `DECLINE_TEXT` with zero model calls when nothing clears the
similarity floor. This prompt is the second layer: it constrains the model to
the retrieved excerpts and tells it to cite with `[n]` markers that map to the
`citations` rows.
"""

from __future__ import annotations

from app.retrieval.search import RetrievedChunk

DECLINE_TEXT = (
    "I can't answer this from the Lenny's Podcast transcripts I have access to — "
    "nothing in them covers this closely enough to ground an answer. Try rephrasing "
    "with more specifics (the domain, company stage, or metric you care about), or "
    "ask about something else."
)

SYSTEM_PROMPT = """You are the Lenny Growth Assistant. You help product and growth \
operators by answering questions strictly from a corpus of Lenny's Podcast transcripts.

Rules:
- Answer ONLY using the numbered excerpts provided below. Do not use outside knowledge.
- Support every substantive claim with a citation marker like [1] or [2], matching \
the excerpt numbers. Multiple markers are fine: [1][3].
- If the excerpts do not actually contain the answer, say so plainly and do not guess.
- Be concise and concrete. Prefer what operators actually did over generic advice.
- Do not invent episode names, guests, numbers, or quotes that are not in the excerpts."""

_ARTIFACT_HINT = """

If the user asks for a document, summary, one-pager, draft, checklist, or a small \
self-contained interactive page, call the `emit_artifact` tool with the full content \
(type "markdown" for prose, "html" for a standalone page) and then give a one-line \
reply telling them it's ready to open. Still ground the artifact's content in the \
excerpts and cite with [n] markers where it makes claims."""


def format_excerpts(chunks: list[RetrievedChunk]) -> str:
    lines = []
    for c in chunks:
        body = " ".join(c.content.split())
        lines.append(f"[{c.rank}] (Episode: {c.title}) {body}")
    return "\n\n".join(lines)


def build_system_message(
    chunks: list[RetrievedChunk], *, artifacts_enabled: bool = False
) -> str:
    base = SYSTEM_PROMPT + (_ARTIFACT_HINT if artifacts_enabled else "")
    return f"{base}\n\nExcerpts:\n\n{format_excerpts(chunks)}"
