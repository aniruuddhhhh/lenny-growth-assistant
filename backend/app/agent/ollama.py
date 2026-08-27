"""OllamaAgentProvider — a hand-rolled agent loop against a local Ollama server.

This is the demo path (SPEC.md section 1): zero API keys, runs against
`qwen2.5:3b` on the host. It does not use the Claude Agent SDK — that drives
Claude models and is wired up separately in Phase 4 as `ClaudeAgentProvider`.

The loop is deliberately small: call `/api/chat` with the tool specs, run any
tool calls the model emits through the shared registry, feed the results back,
repeat up to `MAX_ITERATIONS`. `RETRIEVAL_TOP_K` stays at 6 and `num_ctx` at
8192 — a 3B model degrades sharply as context grows (SPEC.md section 0).
"""

from __future__ import annotations

import json

import httpx
import structlog

from app.agent.base import AgentProvider, AgentResult, LLMMessage
from app.agent.tools import ToolRegistry
from app.config import settings
from app.errors import AppError

log = structlog.get_logger()

MAX_ITERATIONS = 4


class OllamaAgentProvider(AgentProvider):
    name = "ollama"

    def __init__(self, model: str | None = None, base_url: str | None = None):
        self.model = model or settings.ollama_model
        self.base_url = (base_url or settings.ollama_base_url).rstrip("/")
        self.timeout = settings.ollama_timeout_s

    def _chat(self, messages: list[dict], tools: list[dict]) -> dict:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": {"num_ctx": settings.ollama_num_ctx, "temperature": 0.2},
        }
        if tools:
            payload["tools"] = tools
        try:
            resp = httpx.post(
                f"{self.base_url}/api/chat", json=payload, timeout=self.timeout
            )
        except httpx.TimeoutException as exc:
            raise AppError("MODEL_TIMEOUT", detail=f"Ollama did not respond within {self.timeout}s") from exc
        except httpx.HTTPError as exc:
            raise AppError("OLLAMA_UNAVAILABLE", detail=f"{type(exc).__name__}: {exc}") from exc

        if resp.status_code == 404:
            raise AppError(
                "OLLAMA_UNAVAILABLE",
                detail=f"model '{self.model}' not found on the Ollama host — run `ollama pull {self.model}`",
            )
        if resp.status_code >= 500:
            raise AppError("OLLAMA_UNAVAILABLE", detail=f"Ollama returned {resp.status_code}: {resp.text[:200]}")
        if resp.status_code >= 400:
            raise AppError("OLLAMA_UNAVAILABLE", detail=f"Ollama rejected the request ({resp.status_code}): {resp.text[:200]}")
        return resp.json()

    def run(self, messages: list[LLMMessage], tools: ToolRegistry) -> AgentResult:
        import time

        wire: list[dict] = [{"role": m.role, "content": m.content} for m in messages]
        specs = tools.specs()
        prompt_tokens = 0
        completion_tokens = 0
        tool_calls_made = 0
        tool_names: list[str] = []

        started = time.perf_counter()
        for _ in range(MAX_ITERATIONS):
            data = self._chat(wire, specs)
            msg = data.get("message", {}) or {}
            prompt_tokens = data.get("prompt_eval_count") or prompt_tokens
            completion_tokens += data.get("eval_count") or 0

            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                latency_ms = int((time.perf_counter() - started) * 1000)
                log.info(
                    "model.call",
                    provider=self.name,
                    model=self.model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    tool_calls=tool_calls_made,
                    latency_ms=latency_ms,
                )
                return AgentResult(
                    content=(msg.get("content") or "").strip(),
                    provider=self.name,
                    model=self.model,
                    latency_ms=latency_ms,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    tool_calls_made=tool_calls_made,
                    tool_names=tool_names,
                )

            wire.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": tool_calls})
            for tc in tool_calls:
                fn = tc.get("function", {}) or {}
                tname = fn.get("name", "")
                args = fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except json.JSONDecodeError:
                        args = {}
                tool_calls_made += 1
                tool_names.append(tname)
                result = tools.call(tname, args) if tname in tools else json.dumps(
                    {"error": f"unknown tool: {tname}"}
                )
                wire.append({"role": "tool", "content": result})

        # Ran out of iterations still wanting tools — force a final answer.
        wire.append(
            {
                "role": "user",
                "content": "Stop searching and answer now using what you have. If it is not enough, say you cannot answer from the transcripts.",
            }
        )
        data = self._chat(wire, [])
        msg = data.get("message", {}) or {}
        completion_tokens += data.get("eval_count") or 0
        latency_ms = int((time.perf_counter() - started) * 1000)
        log.info(
            "model.call",
            provider=self.name,
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            tool_calls=tool_calls_made,
            latency_ms=latency_ms,
            note="max_iterations_forced_answer",
        )
        return AgentResult(
            content=(msg.get("content") or "").strip(),
            provider=self.name,
            model=self.model,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            tool_calls_made=tool_calls_made,
            tool_names=tool_names,
        )
