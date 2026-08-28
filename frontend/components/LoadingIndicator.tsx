"use client";

// design.md §4 (Sending / Waiting >10s) and §9 ("Elapsed seconds during
// generation"). The only animation in the product (design.md §7); it respects
// prefers-reduced-motion via globals.css.

export function LoadingIndicator({ elapsed }: { elapsed: number }) {
  return (
    <div
      className="flex flex-col gap-1 text-neutral-600"
      role="status"
      aria-live="polite"
      aria-busy="true"
    >
      <div className="flex items-center gap-2">
        <span className="flex gap-1" aria-hidden="true">
          <span className="h-2 w-2 animate-pulse rounded-full bg-neutral-400 [animation-delay:0ms]" />
          <span className="h-2 w-2 animate-pulse rounded-full bg-neutral-400 [animation-delay:150ms]" />
          <span className="h-2 w-2 animate-pulse rounded-full bg-neutral-400 [animation-delay:300ms]" />
        </span>
        <span className="text-sm tabular-nums">
          Thinking&hellip; {elapsed}s
        </span>
      </div>
      {elapsed >= 45 ? (
        <p className="text-sm text-amber-600">
          Still working — a staged essay runs several model passes and can take a
          few minutes on the local model.
        </p>
      ) : elapsed >= 10 ? (
        <p className="text-sm text-amber-600">
          Local models are slower — this usually takes 10&ndash;30 seconds.
        </p>
      ) : null}
    </div>
  );
}
