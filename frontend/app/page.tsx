"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { ApiError, Config, DeepHealth, Message, Session } from "@/lib/types";
import { SessionRail } from "@/components/SessionRail";
import { ProviderBadge } from "@/components/ProviderBadge";
import { Composer } from "@/components/Composer";
import { MessageView } from "@/components/MessageView";
import { LoadingIndicator } from "@/components/LoadingIndicator";
import { EmptyState } from "@/components/EmptyState";
import { Banner } from "@/components/Banner";

const HEALTH_POLL_MS = 30_000;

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
  const emptyCorpus = code === "EMPTY_CORPUS";
  const timedOut = code === "MODEL_TIMEOUT";
  const cloudErr = code === "CLOUD_KEY_MISSING" || code === "CLOUD_UNAVAILABLE";
  const genericErr =
    !!sendError &&
    !apiDown &&
    !ollamaDown &&
    !dbDown &&
    !emptyCorpus &&
    !timedOut &&
    !cloudErr;

  const composerDisabled = pending || apiDown || ollamaDown || dbDown;
  const composerReason = pending
    ? "Waiting for the current response…"
    : apiDown
      ? "The API server isn't reachable — see the notice above."
      : ollamaDown
        ? "The local model server isn't reachable — see the notice above."
        : dbDown
          ? "The database isn't reachable — see the notice above."
          : undefined;

  const showEmptyState = !activeId && messages.length === 0 && !pending;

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

              {showEmptyState ? (
                <EmptyState onPick={handleSend} />
              ) : loadingMessages ? (
                <p className="text-sm text-neutral-500">Loading conversation…</p>
              ) : (
                <ol className="flex flex-col gap-6" aria-live="polite">
                  {messages.map((m) => (
                    <MessageView key={m.id} message={m} />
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
      </div>
    </div>
  );
}
