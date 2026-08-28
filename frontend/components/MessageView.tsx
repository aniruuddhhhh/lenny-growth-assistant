"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Message } from "@/lib/types";
import { CitationGroup } from "./CitationGroup";

// design.md §3.1 (Message) + §4 (Honest decline).

function isHonestDecline(m: Message): boolean {
  // Every grounded answer carries at least one citation (the backend falls back
  // to citing all supplied chunks when the model emits no [n] markers — see
  // api/messages.py). So an assistant message with zero citations is the
  // code-level NO_RELEVANT_CONTEXT short-circuit: an honest decline.
  return m.role === "assistant" && m.citations.length === 0;
}

function UserMessage({ content }: { content: string }) {
  return (
    <li className="flex justify-end">
      <div className="max-w-[80%] whitespace-pre-wrap rounded-lg bg-neutral-100 px-4 py-2.5 text-[15px] leading-relaxed text-neutral-900">
        {content}
      </div>
    </li>
  );
}

function AssistantMessage({ message }: { message: Message }) {
  const decline = isHonestDecline(message);
  return (
    <li className="flex flex-col">
      <div
        className={
          decline
            ? "rounded-lg border border-neutral-200 bg-neutral-50 px-4 py-3"
            : ""
        }
      >
        {decline && (
          <p className="mb-1 text-xs font-medium uppercase tracking-wide text-neutral-500">
            No grounded answer
          </p>
        )}
        <div className="assistant-markdown text-[15px] leading-relaxed text-neutral-900">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            /* Keep one h1 on the page (design.md §7): the page owns it, so
               model-emitted markdown headings are shifted down. */
            components={{ h1: "h4", h2: "h4", h3: "h5", h4: "h5", h5: "h6" }}
          >
            {message.content}
          </ReactMarkdown>
        </div>
        {!decline && (
          <CitationGroup
            citations={message.citations}
            source={message.citations_source}
          />
        )}
      </div>
      {message.provider && (
        <p className="mt-1.5 text-xs text-neutral-500">
          {message.provider}
          {message.model ? ` · ${message.model}` : ""}
          {message.latency_ms != null
            ? ` · ${(message.latency_ms / 1000).toFixed(1)}s`
            : ""}
        </p>
      )}
    </li>
  );
}

export function MessageView({ message }: { message: Message }) {
  if (message.role === "user") return <UserMessage content={message.content} />;
  return <AssistantMessage message={message} />;
}
