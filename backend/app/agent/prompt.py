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


def format_excerpts(chunks: list[RetrievedChunk]) -> str:
    lines = []
    for c in chunks:
        body = " ".join(c.content.split())
        lines.append(f"[{c.rank}] (Episode: {c.title}) {body}")
    return "\n\n".join(lines)


def build_system_message(chunks: list[RetrievedChunk]) -> str:
    return f"{SYSTEM_PROMPT}\n\nExcerpts:\n\n{format_excerpts(chunks)}"
