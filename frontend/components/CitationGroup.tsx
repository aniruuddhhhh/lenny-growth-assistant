"use client";

import { useState } from "react";
import { Citation, CitationsSource } from "@/lib/types";

// design.md §3.2 — "the most important component in the product, and the one
// most likely to be built wrong." Group by episode, never list by chunk.

interface Group {
  title: string;
  guest: string | null;
  sourceUrl: string | null;
  passages: Citation[];
  topScore: number;
}

function groupByEpisode(citations: Citation[]): Group[] {
  const map = new Map<string, Group>();
  for (const c of citations) {
    const g = map.get(c.title);
    const score = c.score ?? 0;
    if (g) {
      g.passages.push(c);
      g.topScore = Math.max(g.topScore, score);
    } else {
      map.set(c.title, {
        title: c.title,
        guest: c.guest,
        sourceUrl: c.source_url,
        passages: [c],
        topScore: score,
      });
    }
  }
  const groups = [...map.values()];
  for (const g of groups) {
    g.passages.sort((a, b) => (a.rank ?? 99) - (b.rank ?? 99));
  }
  // "Ordered by the highest-scoring passage in each group."
  groups.sort((a, b) => b.topScore - a.topScore);
  return groups;
}

function passageLabel(n: number) {
  return n === 1 ? "1 passage" : `${n} passages`;
}

function EpisodeRow({ group }: { group: Group }) {
  const [open, setOpen] = useState(false);
  const count = group.passages.length;
  return (
    <li className="border-t border-neutral-200 first:border-t-0">
      <div className="flex items-start gap-2 py-2">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          aria-label={`Show ${passageLabel(count)} from ${group.title}`}
          className="mt-0.5 shrink-0 rounded text-neutral-500 hover:text-neutral-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
        >
          <span
            aria-hidden="true"
            className={`inline-block transition-transform ${open ? "rotate-90" : ""}`}
          >
            &#9656;
          </span>
        </button>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
            <span className="min-w-0 text-[15px] text-neutral-900">
              {group.sourceUrl ? (
                <a
                  href={group.sourceUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="text-blue-600 underline decoration-blue-300 underline-offset-2 hover:decoration-blue-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
                >
                  {group.title}
                </a>
              ) : (
                group.title
              )}
              {group.guest && (
                <span className="text-neutral-600"> — {group.guest}</span>
              )}
            </span>
            <span className="shrink-0 text-sm text-neutral-600 tabular-nums">
              {passageLabel(count)}
            </span>
          </div>

          {open && (
            <ol className="mt-2 space-y-2">
              {group.passages.map((p) => (
                <li
                  key={p.chunk_id}
                  className="rounded-lg bg-neutral-50 p-3 text-sm text-neutral-700"
                >
                  <div className="mb-1 flex flex-wrap gap-x-3 text-xs text-neutral-500 tabular-nums">
                    {p.rank != null && <span>Passage [{p.rank}]</span>}
                    <span>chunk {p.chunk_index}</span>
                    {p.score != null && <span>score {p.score.toFixed(2)}</span>}
                  </div>
                  <p className="whitespace-pre-wrap leading-relaxed">
                    {p.content}
                  </p>
                </li>
              ))}
            </ol>
          )}
        </div>
      </div>
    </li>
  );
}

export function CitationGroup({
  citations,
  source,
}: {
  citations: Citation[];
  source: CitationsSource;
}) {
  // source === null -> no retrieval occurred, render nothing (design.md §3.2 table).
  if (!source || citations.length === 0) return null;

  const groups = groupByEpisode(citations);
  const header = source === "markers" ? "Sources cited" : "Sources consulted";

  return (
    <section className="mt-4 border-t border-neutral-200 pt-3">
      <h3 className="text-sm font-semibold text-neutral-900">
        {header} ({groups.length})
      </h3>
      <ul className="mt-1">
        {groups.map((g) => (
          <EpisodeRow key={g.title} group={g} />
        ))}
      </ul>
    </section>
  );
}
