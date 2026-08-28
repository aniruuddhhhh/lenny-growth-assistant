"use client";

import { ReactNode } from "react";
import { Session } from "@/lib/types";

// design.md §2 / §9 — sessions in a rail (not a dropdown) so it stays
// continuously visible that conversations are separate. New-chat at top,
// newest-first, provider badge pinned at the bottom.

export function SessionRail({
  sessions,
  activeId,
  labelFor,
  onNew,
  onSelect,
  onDelete,
  badge,
}: {
  sessions: Session[];
  activeId: string | null;
  labelFor: (s: Session) => string;
  onNew: () => void;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  badge: ReactNode;
}) {
  return (
    <nav
      aria-label="Sessions"
      className="flex h-full w-full flex-col bg-neutral-50"
    >
      <div className="p-3">
        <button
          type="button"
          onClick={onNew}
          className="w-full rounded-lg border border-neutral-300 bg-white px-3 py-2 text-left text-sm font-medium text-neutral-900 hover:border-blue-600 hover:text-blue-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600"
        >
          + New chat
        </button>
      </div>

      <ul className="flex-1 overflow-y-auto px-2 pb-2">
        {sessions.length === 0 && (
          <li className="px-2 py-2 text-sm text-neutral-500">No sessions yet.</li>
        )}
        {sessions.map((s) => {
          const active = s.id === activeId;
          return (
            <li key={s.id} className="group relative">
              <button
                type="button"
                onClick={() => onSelect(s.id)}
                aria-current={active ? "true" : undefined}
                className={`w-full truncate rounded-lg px-2.5 py-2 pr-7 text-left text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 ${
                  active
                    ? "bg-blue-50 font-medium text-blue-800"
                    : "text-neutral-700 hover:bg-neutral-100"
                }`}
              >
                {labelFor(s)}
              </button>
              <button
                type="button"
                onClick={() => onDelete(s.id)}
                aria-label={`Delete ${labelFor(s)}`}
                className="absolute right-1 top-1/2 hidden -translate-y-1/2 rounded p-1 text-neutral-400 hover:text-red-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 group-focus-within:block group-hover:block"
              >
                &times;
              </button>
            </li>
          );
        })}
      </ul>

      <div className="border-t border-neutral-200 p-3">{badge}</div>
    </nav>
  );
}
