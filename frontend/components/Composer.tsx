"use client";

import { useLayoutEffect, useRef, useState } from "react";

// design.md §3.3 — auto-growing to 5 lines then scrolling, Enter sends,
// Shift+Enter newline, disabled with a *visible reason*, never silently.

const LINE_HEIGHT = 24;
const MAX_LINES = 5;

export function Composer({
  onSend,
  disabled,
  disabledReason,
}: {
  onSend: (text: string) => void;
  disabled: boolean;
  disabledReason?: string;
}) {
  const [value, setValue] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, LINE_HEIGHT * MAX_LINES + 20)}px`;
  }, [value]);

  const submit = () => {
    const text = value.trim();
    if (!text || disabled) return;
    onSend(text);
    setValue("");
  };

  return (
    <div className="border-t border-neutral-200 bg-white px-4 py-3">
      <div className="mx-auto max-w-[760px]">
        {disabled && disabledReason && (
          <p className="mb-2 text-sm text-amber-600">{disabledReason}</p>
        )}
        <div className="flex items-end gap-2 rounded-lg border border-neutral-300 bg-white px-3 py-2 focus-within:border-blue-600">
          <textarea
            ref={ref}
            rows={1}
            value={value}
            disabled={disabled}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit();
              }
            }}
            placeholder="Ask about growth, product, or go-to-market…"
            aria-label="Message"
            className="max-h-[140px] flex-1 resize-none bg-transparent text-[15px] leading-relaxed text-neutral-900 outline-none placeholder:text-neutral-400 disabled:opacity-60"
          />
          <button
            type="button"
            onClick={submit}
            disabled={disabled || !value.trim()}
            className="shrink-0 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Send
          </button>
        </div>
      </div>
    </div>
  );
}
