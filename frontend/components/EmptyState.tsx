"use client";

// design.md §4 (Empty session): product name, one line on what it does, three
// example questions as clickable chips — a blank chat box tells a new user
// nothing about scope.

const EXAMPLES = [
  "How did Superhuman find product-market fit?",
  "What makes a good activation metric for a B2B product?",
  "How do companies structure a founder-led sales motion?",
];

export function EmptyState({ onPick }: { onPick: (q: string) => void }) {
  return (
    <div className="mx-auto max-w-[760px] px-4 py-16">
      <h2 className="text-xl font-semibold text-neutral-900">
        Lenny Growth Assistant
      </h2>
      <p className="mt-2 text-[15px] leading-relaxed text-neutral-600">
        Ask questions about product, growth, and go-to-market. Every answer is
        grounded in Lenny&apos;s Podcast transcripts and shows the passages it
        drew from — if the transcripts don&apos;t cover it, it says so.
      </p>
      <div className="mt-6 flex flex-col gap-2">
        <p className="text-xs font-medium uppercase tracking-wide text-neutral-500">
          Try asking
        </p>
        {EXAMPLES.map((q) => (
          <button
            key={q}
            type="button"
            onClick={() => onPick(q)}
            className="rounded-lg border border-neutral-200 px-3 py-2 text-left text-[15px] text-neutral-800 hover:border-blue-600 hover:text-blue-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
          >
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}
