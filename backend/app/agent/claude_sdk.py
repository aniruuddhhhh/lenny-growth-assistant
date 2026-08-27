"""ClaudeAgentProvider — the cloud path, built on the Claude Agent SDK.

This is the SDK the brief mandates for the agent layer (SPEC.md section 1). It
drives Claude models, needs `ANTHROPIC_API_KEY`, and is entirely optional: the
demo runs on Ollama with no key.

Deliberately thin. We use the SDK's `query()` for a single constrained turn over
already-retrieved context — no built-in filesystem/bash tools, no hooks, no
subagents, no session forking. The local path doesn't get those either; matching
feature sets was never the goal (architecture.md section 6). Grounding still
happens in the orchestrator before this provider is called, so a nothing-above-
floor query makes zero cloud calls too.
"""

from __future__ import annotations

import asyncio
import tempfile
import time

import structlog

from app.agent.base import AgentProvider, AgentResult, LLMMessage
from app.agent.tools import ToolRegistry
from app.config import settings
from app.errors import AppError

log = structlog.get_logger()

# Built-in Claude Code tools we never want in this app.
_BLOCKED_TOOLS = [
    "Bash", "Read", "Write", "Edit", "MultiEdit", "NotebookEdit",
    "Glob", "Grep", "WebSearch", "WebFetch", "Task", "TodoWrite",
]


def sdk_importable() -> bool:
    try:
        import claude_agent_sdk  # noqa: F401
    except Exception:
        return False
    return True


class ClaudeAgentProvider(AgentProvider):
    name = "claude"

    def __init__(self, model: str | None = None, api_key: str | None = None):
        self.model = model or settings.anthropic_model
        self.api_key = api_key or settings.anthropic_api_key
        if not self.api_key:
            raise AppError("CLOUD_KEY_MISSING", detail="ANTHROPIC_API_KEY is not set")
        if not sdk_importable():
            raise AppError("CLOUD_UNAVAILABLE", detail="claude-agent-sdk is not installed")

    def run(self, messages: list[LLMMessage], tools: ToolRegistry) -> AgentResult:
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        convo = [m for m in messages if m.role in ("user", "assistant")]
        # Fold history + question into one prompt string. Thin on purpose:
        # multi-turn structure is a Phase 5 concern.
        prompt = "\n\n".join(f"{m.role.upper()}: {m.content}" for m in convo) or (
            convo[-1].content if convo else ""
        )

        started = time.perf_counter()
        try:
            text, usage, cost, is_error, subtype = asyncio.run(
                self._query(system, prompt)
            )
        except AppError:
            raise
        except asyncio.TimeoutError as exc:
            raise AppError("MODEL_TIMEOUT", detail="Claude Agent SDK did not respond in time") from exc
        except Exception as exc:  # noqa: BLE001 - normalise every SDK failure to an envelope
            stderr = getattr(exc, "stderr", "") or ""
            detail = f"{type(exc).__name__}: {exc}"
            if stderr:
                detail = f"{detail} — {stderr[:400]}"
            if any(s in detail.lower() for s in ("logged in", "api key", "api_key", "authentication", "401", "unauthorized", "x-api-key")):
                raise AppError("CLOUD_KEY_MISSING", detail=detail) from exc
            raise AppError("CLOUD_UNAVAILABLE", detail=detail) from exc

        latency_ms = int((time.perf_counter() - started) * 1000)
        if is_error and not text:
            raise AppError("CLOUD_UNAVAILABLE", detail=f"SDK returned error result ({subtype})")

        prompt_tokens = (usage or {}).get("input_tokens")
        completion_tokens = (usage or {}).get("output_tokens")
        log.info(
            "model.call",
            provider=self.name,
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost,
            latency_ms=latency_ms,
        )
        return AgentResult(
            content=text.strip(),
            provider=self.name,
            model=self.model,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )

    async def _query(self, system: str, prompt: str):
        from claude_agent_sdk import (
            AssistantMessage,
            ClaudeAgentOptions,
            ResultMessage,
            query,
        )

        try:
            from claude_agent_sdk import TextBlock
        except Exception:  # older/newer SDK — fall back to duck typing
            TextBlock = None  # type: ignore

        options = ClaudeAgentOptions(
            system_prompt=system,
            model=self.model,
            allowed_tools=[],
            disallowed_tools=_BLOCKED_TOOLS,
            permission_mode="bypassPermissions",
            max_turns=1,
            setting_sources=[],  # do NOT load this repo's CLAUDE.md / settings
            cwd=tempfile.gettempdir(),
            env={"ANTHROPIC_API_KEY": self.api_key or ""},
        )

        parts: list[str] = []
        usage: dict | None = None
        cost: float | None = None
        is_error = False
        subtype = "success"

        async def _consume():
            nonlocal usage, cost, is_error, subtype
            async for message in query(prompt=prompt, options=options):
                if isinstance(message, AssistantMessage):
                    for block in message.content:
                        if TextBlock is not None and isinstance(block, TextBlock):
                            parts.append(block.text)
                        elif getattr(block, "type", None) == "text" or hasattr(block, "text"):
                            parts.append(getattr(block, "text", ""))
                elif isinstance(message, ResultMessage):
                    usage = getattr(message, "usage", None)
                    cost = getattr(message, "total_cost_usd", None)
                    is_error = bool(getattr(message, "is_error", False))
                    subtype = getattr(message, "subtype", "success")

        await asyncio.wait_for(_consume(), timeout=settings.cloud_timeout_s)
        return "".join(parts), usage, cost, is_error, subtype
