"use client";

import { Config, DeepHealth } from "@/lib/types";

// design.md §3.4 — ambient status, not a control. Dot = health (from
// /health/deep), text = provider·model (from /api/config). Colour is never the
// sole carrier of meaning: the dot always pairs with text (§8).

type Health = "ok" | "degraded" | "down" | "unknown";

function providerHealth(
  config: Config | null,
  health: DeepHealth | null,
): Health {
  if (!config) return "unknown";
  const eff = config.effective_provider;
  const comp = health?.components?.[eff === "claude" ? "cloud_llm" : "ollama"];
  if (!comp) return "unknown";
  if (comp.status === "ok" || comp.status === "available") return "ok";
  if (comp.status === "degraded") return "degraded";
  if (comp.status === "error" || comp.status === "unavailable") return "down";
  return "unknown";
}

const DOT: Record<Health, string> = {
  ok: "bg-green-500",
  degraded: "bg-amber-500",
  down: "bg-red-600",
  unknown: "bg-neutral-400",
};

const DOT_LABEL: Record<Health, string> = {
  ok: "healthy",
  degraded: "degraded",
  down: "unreachable",
  unknown: "status unknown",
};

export function ProviderBadge({
  config,
  health,
}: {
  config: Config | null;
  health: DeepHealth | null;
}) {
  const h = providerHealth(config, health);

  let text: string;
  let reason: string | undefined;
  if (!config) {
    text = "loading…";
  } else if (config.fallback_active) {
    text = `${config.provider} → ${config.effective_provider} (fallback)`;
    reason =
      config.providers?.[config.provider]?.detail ??
      "Configured provider is unavailable; using the local model.";
  } else {
    text = `${config.effective_provider} · ${config.model}`;
    const comp =
      health?.components?.[
        config.effective_provider === "claude" ? "cloud_llm" : "ollama"
      ];
    reason = comp?.detail ?? undefined;
  }

  const title = reason
    ? `${DOT_LABEL[h]} — ${reason}`
    : `Model provider: ${DOT_LABEL[h]}`;

  return (
    <div
      className="flex items-center gap-2 rounded-lg border border-neutral-200 bg-white px-2.5 py-1.5 text-sm text-neutral-700"
      title={title}
      tabIndex={0}
    >
      <span
        className={`h-2 w-2 shrink-0 rounded-full ${DOT[h]}`}
        aria-hidden="true"
      />
      <span className="truncate">{text}</span>
      <span className="sr-only"> ({DOT_LABEL[h]})</span>
    </div>
  );
}
