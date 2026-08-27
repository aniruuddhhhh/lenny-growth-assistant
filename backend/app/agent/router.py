"""Provider selection from `LLM_PROVIDER` (SPEC.md section 1).

Two providers behind one interface. `LLM_PROVIDER=ollama` (default, zero keys)
uses the hand-rolled loop; `LLM_PROVIDER=claude` uses the Claude Agent SDK and
needs `ANTHROPIC_API_KEY`. If `claude` is selected without a usable key the app
still starts and the local path still works — the cloud call is what fails,
with a structured `CLOUD_KEY_MISSING` envelope, and `/api/config` shows the
provider as unavailable so the UI can disable the toggle.
"""

from __future__ import annotations

import structlog

from app.agent.base import AgentProvider
from app.agent.ollama import OllamaAgentProvider
from app.config import settings
from app.errors import AppError

log = structlog.get_logger()


def cloud_available() -> tuple[bool, str | None]:
    """(available, reason-it-isn't). Availability here means *configured* — key
    present and SDK importable — not liveness. `/health/deep` does the live check."""
    if not settings.anthropic_api_key:
        return False, "ANTHROPIC_API_KEY is not set"
    from app.agent.claude_sdk import sdk_importable

    if not sdk_importable():
        return False, "claude-agent-sdk is not installed"
    return True, None


def effective_provider() -> str:
    """The provider that will actually answer. `LLM_PROVIDER=claude` with no
    usable key falls back to the local path — degraded, never dead
    (architecture.md section 6)."""
    if settings.llm_provider == "claude" and not cloud_available()[0]:
        return "ollama"
    return settings.llm_provider


def get_provider(name: str | None = None) -> AgentProvider:
    name = name or effective_provider()
    if name == "claude":
        ok, reason = cloud_available()
        if not ok:
            # Shouldn't happen via effective_provider(), but guard direct callers.
            raise AppError("CLOUD_KEY_MISSING", detail=reason)
        from app.agent.claude_sdk import ClaudeAgentProvider

        return ClaudeAgentProvider()
    if settings.llm_provider == "claude" and name == "ollama":
        log.warning("provider.fallback", requested="claude", using="ollama", reason=cloud_available()[1])
    return OllamaAgentProvider()
