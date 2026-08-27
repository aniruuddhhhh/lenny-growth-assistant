"""Provider selection from `LLM_PROVIDER` (SPEC.md section 1).

Phase 3 wires only the local path. `ClaudeAgentProvider` (the cloud path) lands
in Phase 4; until then, `LLM_PROVIDER=claude` reports as unavailable rather than
crashing at boot — degraded, never dead.
"""

from __future__ import annotations

import structlog

from app.agent.base import AgentProvider
from app.agent.ollama import OllamaAgentProvider
from app.config import settings
from app.errors import AppError

log = structlog.get_logger()


def cloud_available() -> bool:
    # Phase 4 also checks for ClaudeAgentProvider import + ANTHROPIC_API_KEY.
    return False


def get_provider() -> AgentProvider:
    if settings.llm_provider == "claude":
        raise AppError(
            "CLOUD_KEY_MISSING",
            detail="the Claude Agent SDK provider is not wired up yet (Phase 4); set LLM_PROVIDER=ollama",
        )
    return OllamaAgentProvider()
