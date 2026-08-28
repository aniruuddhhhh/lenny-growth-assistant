"""Shared tool registry.

Both `OllamaAgentProvider` (Phase 3) and `ClaudeAgentProvider` (Phase 4) call
into the *same* registry, so a tool is defined once and behaves identically on
both paths. Tool specs are emitted in the OpenAI/Ollama `tools` JSON shape;
`agent/claude_sdk.py` will adapt the same `Tool` objects to the SDK's shape.

Phase 3 registers one tool: `search_transcripts`, a thin wrapper over
`retrieval.search`. Phase 6/7 add artifact emission and the Ship 30 skill.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable

import structlog
from sqlalchemy.orm import Session

from app.retrieval import search as search_mod

log = structlog.get_logger()

MAX_TOOL_RESULT_CHARS = 6000


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict  # JSON Schema for the arguments object
    handler: Callable[..., str]


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}
        # Ids of artifacts emitted via `emit_artifact` during the current turn.
        # The orchestrator reads this after `provider.run()` and links them to
        # the assistant message it persists.
        self.artifacts_emitted: list[str] = []

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def __len__(self) -> int:
        return len(self._tools)

    def specs(self) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            }
            for t in self._tools.values()
        ]

    def call(self, name: str, arguments: dict) -> str:
        tool = self._tools.get(name)
        if tool is None:
            return json.dumps({"error": f"unknown tool: {name}"})
        try:
            result = tool.handler(**arguments)
        except TypeError as exc:
            return json.dumps({"error": f"bad arguments for {name}: {exc}"})
        if len(result) > MAX_TOOL_RESULT_CHARS:
            result = result[:MAX_TOOL_RESULT_CHARS] + "\n…[truncated]"
        log.info("tool.call", tool=name, args=arguments, result_chars=len(result))
        return result


def _search_transcripts_handler(db: Session) -> Callable[..., str]:
    def handler(query: str, top_k: int | None = None) -> str:
        try:
            chunks = search_mod.search_above_floor(db, query, top_k)
        except search_mod.EmptyCorpusError:
            return json.dumps({"error": "EMPTY_CORPUS", "chunks": []})
        if not chunks:
            return json.dumps({"chunks": [], "note": "nothing cleared the similarity floor"})
        return json.dumps(
            {
                "chunks": [
                    {
                        "rank": c.rank,
                        "episode": c.title,
                        "score": round(c.score, 3),
                        "content": c.content,
                    }
                    for c in chunks
                ]
            }
        )

    return handler


def _emit_artifact_handler(db: Session, session_id, reg: "ToolRegistry") -> Callable[..., str]:
    def handler(type: str, content: str, title: str | None = None) -> str:
        from app.skills.artifact import create_artifact

        try:
            art = create_artifact(
                db, session_id=session_id, type=type, title=title, content=content
            )
        except ValueError as exc:
            return json.dumps({"error": str(exc)})
        reg.artifacts_emitted.append(str(art.id))
        return json.dumps(
            {"artifact_id": str(art.id), "type": art.type, "title": art.title, "status": "created"}
        )

    return handler


def build_default_registry(db: Session, session_id=None) -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(
        Tool(
            name="search_transcripts",
            description=(
                "Search the Lenny's Podcast transcript corpus for passages relevant "
                "to a query. Returns ranked excerpts with their episode titles and "
                "similarity scores. Use this to find supporting material before "
                "answering, or to look up an additional detail mid-answer."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "What to search for."},
                    "top_k": {
                        "type": "integer",
                        "description": "How many excerpts to return (default 6).",
                    },
                },
                "required": ["query"],
            },
            handler=_search_transcripts_handler(db),
        )
    )
    if session_id is not None:
        reg.register(
            Tool(
                name="emit_artifact",
                description=(
                    "Create a standalone document the user can open beside the chat: "
                    "a longer written piece ('markdown') or a self-contained interactive "
                    "page ('html'). Use this when the user asks for a summary, a draft, a "
                    "one-pager, a checklist, or a small interactive demo — not for a normal "
                    "conversational reply. HTML runs in a locked-down sandbox with no network "
                    "access. Returns the artifact id."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "type": {
                            "type": "string",
                            "enum": ["markdown", "html"],
                            "description": "'markdown' for prose, 'html' for a self-contained page.",
                        },
                        "content": {
                            "type": "string",
                            "description": (
                                "The full artifact body. For 'html', a complete document "
                                "(<!doctype html> … </html>); inline CSS/JS only, no external URLs."
                            ),
                        },
                        "title": {"type": "string", "description": "Short human-readable title."},
                    },
                    "required": ["type", "content"],
                },
                handler=_emit_artifact_handler(db, session_id, reg),
            )
        )
    return reg
