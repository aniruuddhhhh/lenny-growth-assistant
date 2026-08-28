"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import {
  ApiError,
  Artifact,
  Config,
  DeepHealth,
  Message,
  Session,
} from "@/lib/types";
import { SessionRail } from "@/components/SessionRail";
import { ArtifactViewer } from "@/components/ArtifactViewer";
import { ProviderBadge } from "@/components/ProviderBadge";
import { Composer } from "@/components/Composer";
import { MessageView } from "@/components/MessageView";
import { LoadingIndicator } from "@/components/LoadingIndicator";
import { EmptyState } from "@/components/EmptyState";
import { Banner } from "@/components/Banner";

const HEALTH_POLL_MS = 30_000;

function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia(query);
    const on = () => setMatches(mq.matches);
    on();
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, [query]);
  return matches;
}

function optimisticUser(sessionId: string, content: string): Message {
  return {
    id: `tmp-${Date.now()}`,
    session_id: sessionId,
    role: "user",
    content,
    provider: null,
    model: null,
    latency_ms: null,
    token_count: null,
    created_at: new Date().toISOString(),
    artifact_id: null,
    citations: [],
    citations_source: null,
  };
}

export default function Home() {
  const [config, setConfig] = useState<Config | null>(null);
  const [health, setHealth] = useState<DeepHealth | null>(null);

  const [sessions, setSessions] = useState<Session[]>([]);
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [activeId, setActiveId] = useState<string | null>(null);

  const [messages, setMessages] = useState<Message[]>([]);
  const [loadingMessages, setLoadingMessages] = useState(false);

  const [pending, setPending] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [sendError, setSendError] = useState<ApiError | null>(null);
  const [lastText, setLastText] = useState<string | null>(null);

  const [railOpen, setRailOpen] = useState(false);

  const [artifactId, setArtifactId] = useState<string | null>(null);
  const [artifact, setArtifact] = useState<Artifact | null>(null);
  const [artifactError, setArtifactError] = useState<string | null>(null);
  const artifactTriggerRef = useRef<HTMLElement | null>(null);

  const isXl = useMediaQuery("(min-width: 1280px)");

  const endRef = useRef<HTMLDivElement>(null);
  // activeId as a ref, so an in-flight send that resolves after the user has
  // switched sessions doesn't write its result into the wrong conversation.
  const activeIdRef = useRef<string | null>(null);
  activeIdRef.current = activeId;
  // a session we just created in handleSend — its messages are already in local
  // state, so skip the one auto-load the activeId effect would otherwise do.
  const skipLoadRef = useRef<string | null>(null);

  // ---- initial load + health polling ----
  useEffect(() => {
    api.config().then(setConfig).catch(() => {});
    api.listSessions().then(setSessions).catch(() => {});
    const poll = () => api.deepHealth().then(setHealth).catch(() => {});
    poll();
    const t = setInterval(poll, HEALTH_POLL_MS);
    return () => clearInterval(t);
  }, []);

  // ---- derive rail labels from each session's first user message ----
  useEffect(() => {
    const missing = sessions.filter((s) => !labels[s.id] && !s.title).slice(0, 40);
    if (missing.length === 0) return;
    let cancelled = false;
    Promise.all(
      missing.map(async (s) => {
        try {
          const d = await api.getSession(s.id);
          return [s.id, d.messages.find((m) => m.role === "user")?.content] as const;
        } catch {
          return [s.id, undefined] as const;
        }
      }),
    ).then((pairs) => {
      if (cancelled) return;
      setLabels((prev) => {
        const next = { ...prev };
        for (const [id, c] of pairs) if (c) next[id] = c;
        return next;
      });
    });
    return () => {
      cancelled = true;
    };
  }, [sessions, labels]);

  // ---- load messages when the active session changes ----
  useEffect(() => {
    if (!activeId) {
      setMessages([]);
      return;
    }
    if (skipLoadRef.current === activeId) {
      skipLoadRef.current = null;
      return;
    }
    let cancelled = false;
    setLoadingMessages(true);
    setSendError(null);
    api
      .listMessages(activeId)
      .then((m) => !cancelled && setMessages(m))
      .catch(() => !cancelled && setMessages([]))
      .finally(() => !cancelled && setLoadingMessages(false));
    return () => {
      cancelled = true;
    };
  }, [activeId]);

  // ---- elapsed-seconds counter while a response is in flight ----
  useEffect(() => {
    if (!pending) return;
    const t = setInterval(() => setElapsed((e) => e + 1), 1000);
    return () => clearInterval(t);
  }, [pending]);

  // ---- keep the newest message in view ----
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, pending]);

  const refreshSessions = useCallback(() => {
    api.listSessions().then(setSessions).catch(() => {});
  }, []);

  const doSend = useCallback(
    async (sessionId: string, text: string) => {
      setPending(true);
      setElapsed(0);
      setSendError(null);
      try {
        const resp = await api.sendMessage(sessionId, text);
        if (activeIdRef.current === sessionId) {
          setMessages((prev) => [...prev, resp.message]);
        }
        refreshSessions();
      } catch (e) {
        if (activeIdRef.current === sessionId) setSendError(e as ApiError);
      } finally {
        setPending(false);
      }
    },
    [refreshSessions],
  );

  const handleSend = useCallback(
    async (text: string) => {
      let id = activeId;
      if (!id) {
        try {
          const s = await api.createSession();
          id = s.id;
          activeIdRef.current = s.id;
          skipLoadRef.current = s.id;
          setSessions((prev) => [s, ...prev]);
          setActiveId(s.id);
          setMessages([]);
        } catch (e) {
          setSendError(e as ApiError);
          return;
        }
      }
      setLabels((prev) => (prev[id!] ? prev : { ...prev, [id!]: text }));
      setLastText(text);
      setMessages((prev) => [...prev, optimisticUser(id!, text)]);
      await doSend(id, text);
    },
    [activeId, doSend],
  );

  const retry = useCallback(() => {
    if (activeId && lastText) doSend(activeId, lastText);
  }, [activeId, lastText, doSend]);

  // ---- artifact panel ----
  useEffect(() => {
    if (!artifactId) {
      setArtifact(null);
      setArtifactError(null);
      return;
    }
    let cancelled = false;
    setArtifact(null);
    setArtifactError(null);
    api
      .getArtifact(artifactId)
      .then((a) => !cancelled && setArtifact(a))
      .catch((e) => {
        if (cancelled) return;
        setArtifactError(
          e instanceof ApiError ? e.message : "Could not load the artifact.",
        );
      });
    return () => {
      cancelled = true;
    };
  }, [artifactId]);

  const openArtifact = useCallback((id: string) => {
    artifactTriggerRef.current =
      (document.activeElement as HTMLElement | null) ?? null;
    setArtifactId(id);
  }, []);

  const closeArtifact = useCallback(() => {
    setArtifactId(null);
    // Return focus to the message control that opened the panel (design.md §7).
    artifactTriggerRef.current?.focus();
    artifactTriggerRef.current = null;
  }, []);

  // A closed session or a switch clears the panel.
  useEffect(() => {
    setArtifactId(null);
  }, [activeId]);

  // Esc closes the panel even while it's still loading (ArtifactViewer owns this
  // once the content is in).
  useEffect(() => {
    if (!artifactId || artifact) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && closeArtifact();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [artifactId, artifact, closeArtifact]);

  const handleNew = useCallback(() => {
    setActiveId(null);
    setMessages([]);
    setSendError(null);
    setRailOpen(false);
  }, []);

  const handleSelect = useCallback((id: string) => {
    setActiveId(id);
    setRailOpen(false);
  }, []);

  const handleDelete = useCallback(
    async (id: string) => {
      try {
        await api.deleteSession(id);
      } catch {
        /* fall through to refresh anyway */
      }
      setSessions((prev) => prev.filter((s) => s.id !== id));
      if (activeId === id) {
        setActiveId(null);
        setMessages([]);
      }
    },
    [activeId],
  );

  const labelFor = useCallback(
    (s: Session) => labels[s.id] || s.title || "New chat",
    [labels],
  );

  // ---- error / availability derivation (design.md §4) ----
  const code = sendError?.code;
  const apiDown = code === "NETWORK_ERROR";
  const ollamaDown =
    code === "OLLAMA_UNAVAILABLE" ||
    (config?.effective_provider === "ollama" &&
      health?.components?.ollama?.status === "error");
  const dbDown =
    code === "DB_UNAVAILABLE" || health?.components?.db?.status === "error";
  // Postgres is reachable but the schema was never created (migrations run on
  // API startup and during ingest; this only shows if startup migration failed).
  const dbUninitialized =
    !dbDown && health?.components?.db?.status === "uninitialized";
  const emptyCorpus = code === "EMPTY_CORPUS";
  const timedOut = code === "MODEL_TIMEOUT";
  const cloudErr = code === "CLOUD_KEY_MISSING" || code === "CLOUD_UNAVAILABLE";
  const genericErr =
    !!sendError &&
    !apiDown &&
    !ollamaDown &&
    !dbDown &&
    !dbUninitialized &&
    !emptyCorpus &&
    !timedOut &&
    !cloudErr;

  const composerDisabled =
    pending || apiDown || ollamaDown || dbDown || dbUninitialized;
  const composerReason = pending
    ? "Waiting for the current response…"
    : apiDown
      ? "The API server isn't reachable — see the notice above."
      : ollamaDown
        ? "The local model server isn't reachable — see the notice above."
        : dbDown
          ? "The database isn't reachable — see the notice above."
          : dbUninitialized
            ? "The database schema isn't initialised — see the notice above."
            : undefined;

  const showEmptyState = !activeId && messages.length === 0 && !pending;

  const panelBody = artifact ? (
    <ArtifactViewer artifact={artifact} onClose={closeArtifact} />
  ) : (
    <section
      aria-label="Artifact viewer"
      className="flex h-full flex-col bg-white"
    >
      <header className="flex items-center justify-between border-b border-neutral-200 px-4 py-3">
        <h2 className="text-[15px] font-semibold text-neutral-900">Artifact</h2>
        <button
          type="button"
          onClick={closeArtifact}
          aria-label="Close artifact"
          className="rounded-lg border border-neutral-300 px-2 py-1 text-sm text-neutral-700 hover:border-neutral-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
        >
          &times;
        </button>
      </header>
      <p className="p-4 text-sm text-neutral-600">
        {artifactError ?? "Loading artifact…"}
      </p>
    </section>
  );

  const rail = (
    <SessionRail
      sessions={sessions}
      activeId={activeId}
      labelFor={labelFor}
      onNew={handleNew}
      onSelect={handleSelect}
      onDelete={handleDelete}
      badge={<ProviderBadge config={config} health={health} />}
    />
  );

  return (
    <div className="flex h-screen flex-col">
      <h1 className="sr-only">Lenny Growth Assistant</h1>

      {/* below xl: slim bar with the rail toggle */}
      <div className="flex items-center gap-2 border-b border-neutral-200 px-3 py-2 xl:hidden">
        <button
          type="button"
          onClick={() => setRailOpen(true)}
          aria-label="Open sessions"
          className="rounded-lg border border-neutral-300 px-2 py-1 text-sm text-neutral-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
        >
          ☰ Sessions
        </button>
        <span className="text-sm font-medium text-neutral-900">
          Lenny Growth Assistant
        </span>
      </div>

      <div className="flex min-h-0 flex-1">
        {/* static rail at xl+ */}
        <aside className="hidden w-[240px] shrink-0 border-r border-neutral-200 xl:block">
          {rail}
        </aside>

        {/* drawer below xl */}
        {railOpen && (
          <div className="fixed inset-0 z-40 xl:hidden">
            <button
              type="button"
              aria-label="Close sessions"
              className="absolute inset-0 bg-black/30"
              onClick={() => setRailOpen(false)}
            />
            <div className="absolute left-0 top-0 h-full w-[280px] max-w-[85vw] border-r border-neutral-200 shadow-lg">
              {rail}
            </div>
          </div>
        )}

        {/* conversation */}
        <main className="flex min-w-0 flex-1 flex-col">
          <div className="flex-1 overflow-y-auto">
            <div className="mx-auto max-w-[760px] px-4 py-6">
              {apiDown && (
                <div className="mb-6">
                  <Banner
                    variant="error"
                    heading="The API server isn't reachable."
                    command="docker compose up"
                  >
                    {sendError?.detail || "The request could not be sent."}{" "}
                    Anything already loaded is still shown. Check that the{" "}
                    <code>api</code> container is running.
                  </Banner>
                </div>
              )}

              {dbDown && (
                <div className="mb-6">
                  <Banner variant="error" heading="The database isn't reachable.">
                    Messages already loaded are still shown. New messages can&apos;t
                    be sent until the database recovers. Check that the{" "}
                    <code>db</code> container is running.
                  </Banner>
                </div>
              )}

              {dbUninitialized && (
                <div className="mb-6">
                  <Banner
                    variant="info"
                    heading="The database schema isn't initialised yet."
                    command="docker compose exec api python -m app.ingest"
                  >
                    Postgres is running, but no tables have been created. Run the
                    ingest command — it applies the migrations and loads the
                    transcripts — then reload.
                  </Banner>
                </div>
              )}

              {showEmptyState ? (
                <EmptyState onPick={handleSend} />
              ) : loadingMessages ? (
                <p className="text-sm text-neutral-500">Loading conversation…</p>
              ) : (
                <ol className="flex flex-col gap-6" aria-live="polite">
                  {messages.map((m) => (
                    <MessageView
                      key={m.id}
                      message={m}
                      onOpenArtifact={openArtifact}
                      activeArtifactId={artifactId}
                    />
                  ))}

                  {pending && (
                    <li>
                      <LoadingIndicator elapsed={elapsed} />
                    </li>
                  )}

                  {emptyCorpus && (
                    <li>
                      <Banner
                        variant="info"
                        heading="The knowledge base is empty."
                        command="docker compose exec api python -m app.ingest"
                      >
                        No transcripts have been ingested yet. Run the ingest
                        command, then ask again.
                      </Banner>
                    </li>
                  )}

                  {timedOut && (
                    <li>
                      <Banner
                        variant="warning"
                        heading="The model didn't respond in time."
                      >
                        Your message was kept. Local generation can occasionally
                        exceed the timeout under load.
                        <button
                          type="button"
                          onClick={retry}
                          className="ml-1 font-medium text-blue-600 underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                        >
                          Retry
                        </button>
                      </Banner>
                    </li>
                  )}

                  {cloudErr && (
                    <li>
                      <Banner
                        variant="error"
                        heading="The cloud model provider isn't available."
                      >
                        {sendError?.detail ||
                          "Set ANTHROPIC_API_KEY, or switch LLM_PROVIDER=ollama to use the local model."}{" "}
                        This message failed; the rest of the conversation is
                        untouched.
                      </Banner>
                    </li>
                  )}

                  {genericErr && (
                    <li>
                      <Banner
                        variant="error"
                        heading={sendError?.message || "The request failed."}
                      >
                        {sendError?.detail}
                        {sendError?.requestId && (
                          <span className="mt-1 block text-xs text-neutral-500">
                            request id: {sendError.requestId}
                          </span>
                        )}
                        <button
                          type="button"
                          onClick={retry}
                          className="ml-0 mt-1 block font-medium text-blue-600 underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                        >
                          Retry
                        </button>
                      </Banner>
                    </li>
                  )}
                </ol>
              )}
              <div ref={endRef} />
            </div>
          </div>

          {ollamaDown && (
            <div className="border-t border-neutral-200 bg-white px-4 pt-3">
              <div className="mx-auto max-w-[760px]">
                <Banner
                  variant="error"
                  heading="The local model server isn't reachable."
                  command="OLLAMA_HOST=0.0.0.0 ollama serve"
                >
                  Start Ollama on the host and make sure it listens on all
                  interfaces (on Windows: <code>setx OLLAMA_HOST 0.0.0.0</code>{" "}
                  then restart Ollama). Verify with{" "}
                  <code>curl http://localhost:8000/health/deep</code>.
                </Banner>
              </div>
            </div>
          )}

          <Composer
            onSend={handleSend}
            disabled={composerDisabled}
            disabledReason={composerReason}
          />
        </main>

        {/* artifact panel — xl: in-flow column, conversation compresses (design.md §5) */}
        {artifactId && isXl && (
          <aside className="hidden w-[480px] shrink-0 border-l border-neutral-200 xl:block">
            {panelBody}
          </aside>
        )}
      </div>

      {/* below xl: overlay — 50% sheet on tablet, full-screen with a back control on mobile */}
      {artifactId && !isXl && (
        <div className="fixed inset-0 z-50">
          <button
            type="button"
            aria-label="Close artifact"
            className="absolute inset-0 hidden bg-black/30 md:block"
            onClick={closeArtifact}
          />
          <div className="absolute inset-y-0 right-0 flex w-full flex-col border-l border-neutral-200 bg-white shadow-xl md:w-1/2">
            <button
              type="button"
              onClick={closeArtifact}
              className="border-b border-neutral-200 px-4 py-2 text-left text-sm font-medium text-blue-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:hidden"
            >
              ← Back to conversation
            </button>
            {panelBody}
          </div>
        </div>
      )}
    </div>
  );
}
