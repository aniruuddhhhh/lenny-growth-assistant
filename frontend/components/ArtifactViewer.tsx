"use client";

import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeSanitize from "rehype-sanitize";
import { Artifact } from "@/lib/types";

// design.md §6 — the viewer's design and its security model are one decision.

// Blocks network egress from the frame: no fetch/XHR/WebSocket, no remote
// scripts, no remote images. Inline CSS + inline JS + data: images only.
const CSP =
  "default-src 'none'; style-src 'unsafe-inline'; img-src data:; script-src 'unsafe-inline';";

function withCSP(html: string): string {
  const meta = `<meta http-equiv="Content-Security-Policy" content="${CSP}">`;
  if (/<head[^>]*>/i.test(html)) {
    return html.replace(/<head([^>]*)>/i, `<head$1>${meta}`);
  }
  if (/<html[^>]*>/i.test(html)) {
    return html.replace(/<html([^>]*)>/i, `<html$1><head>${meta}</head>`);
  }
  return `<!doctype html><html><head>${meta}</head><body>${html}</body></html>`;
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        } catch {
          /* clipboard blocked — no-op, button just doesn't confirm */
        }
      }}
      className="rounded-lg border border-neutral-300 px-2 py-1 text-xs text-neutral-700 hover:border-neutral-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
    >
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

export function ArtifactViewer({
  artifact,
  onClose,
}: {
  artifact: Artifact;
  onClose: () => void;
}) {
  const headingRef = useRef<HTMLHeadingElement>(null);

  // Focus moves to the panel heading on open (design.md §7).
  useEffect(() => {
    headingRef.current?.focus();
  }, [artifact.id]);

  // Esc closes the panel (design.md §7).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <section
      aria-label="Artifact viewer"
      className="flex h-full min-h-0 flex-col bg-white"
    >
      <header className="border-b border-neutral-200 px-4 py-3">
        <div className="flex items-start justify-between gap-3">
          <h2
            ref={headingRef}
            tabIndex={-1}
            className="min-w-0 text-[15px] font-semibold text-neutral-900 outline-none"
          >
            {artifact.title || "Untitled artifact"}
          </h2>
          <div className="flex shrink-0 items-center gap-2">
            <span className="rounded-full border border-neutral-300 px-2 py-0.5 text-xs uppercase tracking-wide text-neutral-600">
              {artifact.type}
            </span>
            <CopyButton text={artifact.content} />
            <button
              type="button"
              onClick={onClose}
              aria-label="Close artifact"
              className="rounded-lg border border-neutral-300 px-2 py-1 text-sm text-neutral-700 hover:border-neutral-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
            >
              &times;
            </button>
          </div>
        </div>
        <p className="mt-1.5 text-xs text-neutral-500">
          Rendered in a sandbox — no network access, isolated from the app.
        </p>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {artifact.type === "html" ? (
          <iframe
            /* allow-scripts WITHOUT allow-same-origin: the frame runs in an
               opaque origin — scripts execute but cannot reach the parent DOM,
               cookies, or storage. Adding allow-same-origin would let the frame
               strip its own sandbox and defeat the protection entirely. */
            sandbox="allow-scripts"
            srcDoc={withCSP(artifact.content)}
            referrerPolicy="no-referrer"
            title={artifact.title || "HTML artifact"}
            className="h-full w-full border-0 bg-white"
          />
        ) : (
          <div className="assistant-markdown px-4 py-4 text-[15px] leading-relaxed text-neutral-900">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              /* rehype-sanitize on, rehype-raw deliberately OFF — embedded HTML
                 in the markdown is shown as text, never executed. */
              rehypePlugins={[rehypeSanitize]}
              components={{ h1: "h3", h2: "h3", h3: "h4", h4: "h5" }}
            >
              {artifact.content}
            </ReactMarkdown>
          </div>
        )}
      </div>
    </section>
  );
}
