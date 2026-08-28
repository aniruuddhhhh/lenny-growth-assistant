"use client";

import { ReactNode } from "react";

// design.md §4 ("name what failed, and name the action") + §8 (error banners
// pair colour with an icon and a heading; colour is never the sole signal).

type Variant = "error" | "warning" | "info";

const STYLES: Record<Variant, { box: string; icon: string; mark: string }> = {
  error: {
    box: "border-red-200 bg-red-50",
    icon: "text-red-600",
    mark: "!",
  },
  warning: {
    box: "border-amber-200 bg-amber-50",
    icon: "text-amber-600",
    mark: "!",
  },
  info: {
    box: "border-neutral-200 bg-neutral-50",
    icon: "text-neutral-500",
    mark: "i",
  },
};

export function Banner({
  variant,
  heading,
  children,
  command,
}: {
  variant: Variant;
  heading: string;
  children?: ReactNode;
  command?: string;
}) {
  const s = STYLES[variant];
  return (
    <div className={`rounded-lg border px-4 py-3 ${s.box}`} role="alert">
      <div className="flex gap-2.5">
        <span
          aria-hidden="true"
          className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full border text-[11px] font-bold ${s.icon}`}
        >
          {s.mark}
        </span>
        <div className="min-w-0 text-sm text-neutral-800">
          <p className="font-semibold text-neutral-900">{heading}</p>
          {children && <div className="mt-1 leading-relaxed">{children}</div>}
          {command && (
            <pre className="mt-2 overflow-x-auto rounded bg-white/70 px-2.5 py-1.5 font-mono text-[13px] text-neutral-900">
              {command}
            </pre>
          )}
        </div>
      </div>
    </div>
  );
}
