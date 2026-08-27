"""AgentProvider — the interface both the local and cloud paths implement.

The central architectural decision (SPEC.md section 1): the Claude Agent SDK
drives Claude models, not Ollama, so instead of routing the SDK through a
translation proxy we define one interface with two implementations. Both consume
the **same tool registry** (`agent/tools.py`). Only the loop differs.

Phase 3 builds `OllamaAgentProvider`. `ClaudeAgentProvider` arrives in Phase 4.
`retrieval/` grounding happens in the orchestrator *before* the provider is
called (SPEC.md section 7 hard rule: zero model calls when nothing clears the
floor), so a provider receives already-retrieved context and its job is to
compose a grounded answer — it may still call the `search_transcripts` tool for
follow-up lookups within a turn.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.agent.tools import ToolRegistry


@dataclass
class LLMMessage:
    role: str  # "system" | "user" | "assistant" | "tool"
    content: str


@dataclass
class AgentResult:
    content: str
    provider: str
    model: str
    latency_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    tool_calls_made: int = 0
    tool_names: list[str] = field(default_factory=list)


class AgentProvider(ABC):
    name: str
    model: str

    @abstractmethod
    def run(self, messages: list[LLMMessage], tools: ToolRegistry) -> AgentResult:
        """Run one assistant turn over `messages`, optionally invoking `tools`,
        and return the final text plus telemetry. Must raise `AppError` with a
        catalog code (`OLLAMA_UNAVAILABLE`, `MODEL_TIMEOUT`, ...) on failure —
        never leak a transport exception to the caller."""
        raise NotImplementedError
