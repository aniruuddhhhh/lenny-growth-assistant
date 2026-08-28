# design.md — The Lenny Growth Assistant

---

## 1. Design principles

Four rules. Every decision below traces to one of them.

**1. Grounding is the interface, not a footnote.**
The product's value is that answers are checkable. Sources are part of the
answer, positioned and styled as content — never collapsed into a subtle "view
sources" link the user has to hunt for.

**2. Honest states over reassuring ones.**
When the system cannot answer, it says so plainly and says why. A decline is a
correct outcome, not an error, and it is styled as information rather than as a
failure. Nothing spins indefinitely, and nothing implies success it did not
achieve.

**3. The artifact sits beside the conversation, never replaces it.**
The user is mid-thought. Opening a generated document must not evict the
context that produced it.

**4. Restraint over polish.**
This was built under a hard deadline. It is plainly styled, generously spaced,
and consistent. There is no animation, no theme switching, no component
library. A clean, quiet interface that works completely is worth more than a
decorated one with gaps.

---

## 2. Information architecture

```
┌────────────┬──────────────────────────────┬──────────────────────┐
│  Sessions  │          Conversation        │   Artifact Viewer    │
│            │                              │   (opens on demand)  │
│ + New chat │  ┌────────────────────────┐  │  ┌────────────────┐  │
│            │  │ user message           │  │  │ title    [x]   │  │
│ · Session  │  └────────────────────────┘  │  ├────────────────┤  │
│ · Session  │  ┌────────────────────────┐  │  │                │  │
│ · Session  │  │ assistant message      │  │  │   rendered     │  │
│            │  │ ─────────────────────  │  │  │   content      │  │
│            │  │ Sources cited (2)      │  │  │                │  │
│            │  │  ▸ Episode title    3  │  │  │                │  │
│            │  │  ▸ Episode title    1  │  │  └────────────────┘  │
│            │  └────────────────────────┘  │                      │
│            │  ┌────────────────────────┐  │                      │
│ [ollama ·  │  │ composer          send │  │                      │
│  qwen2.5]  │  └────────────────────────┘  │                      │
└────────────┴──────────────────────────────┴──────────────────────┘
     240px            flexible                    480px
```

Three zones, one purpose each.

**Session rail (240px).** New-chat action at top, sessions newest-first,
provider badge pinned at the bottom. The badge is here rather than in a header
because it is ambient status, not a control — the toggle is configuration, and
configuration is not a chat action.

**Conversation (flexible, max 760px content width).** Messages read top to
bottom, composer fixed at the bottom. Line length is capped for readability
regardless of window width.

**Artifact panel (480px, closed by default).** Slides in from the right. The
conversation compresses; it never disappears.

---

## 3. Components

### 3.1 Message

**User:** right-aligned, subtle filled background, max 80% width.

**Assistant:** left-aligned, full width, no background — it is the primary
content and does not need a container. Markdown rendered: headings, lists,
bold, inline code, blockquotes.

### 3.2 Citation group

The most important component in the product, and the one most likely to be
built wrong.

**Group by episode, never list by chunk.** A single query can legitimately
return six chunks from one episode. Rendering that title six times looks like a
bug.

```
Sources cited (2)
▸ How Snyk built a product-led growth juggernaut — Ben Williams    3 passages
▸ How to nail your product positioning — April Dunford             1 passage
```

- Each row: episode title, guest, passage count. Collapsed by default.
- Expanding reveals each passage excerpt with its chunk index.
- Episode title links to `source_url` in a new tab.
- Ordered by the highest-scoring passage in each group.

**The header text is driven by `citations_source`:**

| Value | Header | Meaning |
|---|---|---|
| `markers` | **Sources cited** | The model emitted inline markers; these are the passages it referenced |
| `fallback` | **Sources consulted** | No inline markers; these are the passages supplied to the model |
| `null` | *(no block rendered)* | No retrieval occurred |

This distinction is not pedantry. The local 3B model rarely emits inline
markers, so "consulted" is the common case. Labelling supplied passages as
*cited* would claim a precision the system does not have — which would
undermine the one thing the product is for.

### 3.3 Composer

Textarea, auto-growing to 5 lines then scrolling. **Enter** sends,
**Shift+Enter** newline. Disabled with visible reason while a response is in
flight. Never silently disabled.

### 3.4 Provider badge

```
● ollama · qwen2.5:3b
```

Dot indicates health, sourced from `/api/config` and `/health/deep`. When
`fallback_active` is true, shows both states explicitly:

```
● claude → ollama (fallback)
```

Hover or focus reveals the reason. A user must never be unsure which model
produced an answer.

### 3.5 Artifact viewer

Header with title, type badge, copy button, close. Body renders by type. See
§6.

A **Ship 30 essay** (Phase 7) surfaces here like any other artifact: the
assistant message is a one-line pointer ("I've drafted a 1,240-word essay …
open the artifact to read it") carrying the retrieved chunks as citations, and
an "Open artifact" button beside it opens the markdown essay in this viewer.
Staged generation takes ~1.5–4 min on the local model, so this turn leans hard
on the **Waiting (>10s)** state — the elapsed-seconds indicator is the only
progress signal until it completes (streaming is out of scope).

---

## 4. Interaction states

Every state below needs a visual treatment. This list is the frontend's
acceptance criteria.

| State | Treatment |
|---|---|
| **Empty session** | Product name, one line on what it does, three example questions as clickable chips. The chips matter — a blank chat box tells a new user nothing about scope. |
| **Sending** | Composer disabled, user message appears immediately, assistant placeholder shows an animated indicator with elapsed seconds. |
| **Waiting (>10s)** | Indicator adds "Local models are slower — this usually takes 10–30 seconds." At >45s it escalates to a staged-essay note ("several model passes … a few minutes"). Sets expectations rather than letting the user assume a hang. |
| **Grounded answer** | Message plus citation group. |
| **Honest decline** (`NO_RELEVANT_CONTEXT`) | Assistant message, neutral styling, no citation block, no error colour. Rendered as an answer because it *is* one. Suggests rephrasing more specifically. |
| **Empty corpus** (`EMPTY_CORPUS`) | Distinct info panel naming the ingest command verbatim. Not styled as a model reply — this is an operator problem, not a conversational one. |
| **Ollama unavailable** | Banner above composer: "The local model server isn't reachable." Shows the start command. Composer disabled. |
| **Cloud unavailable** (`CLOUD_UNAVAILABLE`) | Inline notice on the failed message. Session preserved, other messages untouched. |
| **Model timeout** | Assistant slot shows the timeout with a retry action. The user's message is not lost. |
| **Database unavailable** | Full-width banner ("check the `db` container is running"). Existing messages remain visible. The app degrades; it does not blank. |
| **Schema not initialised** (`db: uninitialized`) | Distinct info banner — Postgres is up but has no tables (startup migration failed). Names the ingest command verbatim. Not the "container isn't running" message, which would be wrong. |
| **Artifact open** | Conversation compresses, artifact slides in, focus moves to the panel heading. |

**Rule across all error states: name what failed, and name the action.** "An
error occurred" is not acceptable anywhere in this product.

---

## 5. Responsive behaviour

| Breakpoint | Layout |
|---|---|
| **≥1280px** | Three columns as drawn. Artifact overlays the rail if space is tight. |
| **768–1279px** | Session rail collapses to an icon button opening a drawer. Artifact takes 50% width. |
| **<768px** | Single column. Sessions in a full-screen drawer. Artifact opens as a full-screen sheet with a back button returning to the conversation. Composer fixed to the viewport bottom. |

On mobile the artifact necessarily covers the conversation. Principle 3 is
preserved by making the return path a single obvious control, not a browser
back gesture.

---

## 6. Artifact rendering and its security surface

The viewer's design and its security model are the same decision.

**Markdown artifacts** render through `react-markdown` with `rehype-sanitize`.
`rehype-raw` is disabled, so embedded HTML is displayed as text rather than
executed. Content is also sanitized server-side before storage, so the database
never holds hostile markup.

**HTML artifacts** render inside a sandboxed iframe:

```jsx
<iframe
  sandbox="allow-scripts"        /* deliberately WITHOUT allow-same-origin */
  srcDoc={withCSP(content)}
  referrerPolicy="no-referrer"
  title={artifact.title}
/>
```

`allow-scripts` without `allow-same-origin` places the frame in an opaque
origin. Scripts run — so a generated interactive snippet actually works — but
they cannot reach the parent DOM, cookies, or storage. **Specifying both flags
together removes the protection entirely**, because the frame can then reach up
and strip its own `sandbox` attribute.

An injected CSP blocks network egress:

```
default-src 'none'; style-src 'unsafe-inline'; img-src data:; script-src 'unsafe-inline';
```

| Capability | HTML | Markdown |
|---|---|---|
| Inline CSS | permitted | permitted (sanitized subset) |
| Inline JS | permitted, opaque origin | blocked |
| Outbound network | blocked by CSP | blocked |
| Parent DOM / cookies / storage | blocked | n/a |
| Remote images | blocked | blocked |
| Forms | blocked (no `allow-forms`) | n/a |
| Top-level navigation | blocked | n/a |
| Raw HTML passthrough | n/a | blocked |

**The viewer states this to the user.** A short line beneath the panel header
reads: *"Rendered in a sandbox — no network access, isolated from the app."*
Users are being shown model-generated code; telling them it is contained is
part of the design, not a technical footnote.

---

## 7. Accessibility

Not a compliance checklist — these are the ones that change whether the product
is usable.

- **Keyboard.** Full operation without a mouse. Logical tab order: rail →
  conversation → composer → artifact. `Esc` closes the artifact panel and
  returns focus to the message that opened it.
- **Live regions.** The assistant response container is `aria-live="polite"` so
  a screen reader announces answers on arrival. The loading indicator uses
  `aria-busy` rather than announcing repeatedly.
- **Focus.** Visible focus rings everywhere, never suppressed. Focus moves to
  the artifact heading on open and returns on close.
- **Labels.** Citation disclosure buttons read as "Show 3 passages from
  *[episode title]*", not "expand". Icon-only buttons carry `aria-label`.
- **Contrast.** Body text at 4.5:1 minimum, including secondary metadata —
  citation counts and timestamps are the usual failures.
- **Structure.** One `h1`, correct heading order within rendered markdown. Chat
  is an ordered list, so message count and position are announced.
- **Motion.** The only animation is the loading indicator; it respects
  `prefers-reduced-motion`.

---

## 8. Visual specification

Tailwind defaults only. No custom design system — see principle 4.

| Token | Value |
|---|---|
| Body type | `text-[15px] leading-relaxed` |
| Content width | `max-w-[760px]` |
| Vertical rhythm | `space-y-6` between messages |
| Radius | `rounded-lg` throughout |
| Surface | `bg-white` / `bg-neutral-50` for the rail |
| Border | `border-neutral-200` |
| Body text | `text-neutral-900`; secondary `text-neutral-600` |
| Accent | `blue-600` — links, focus rings, active session |
| Warning | `amber-600` — fallback active, slow response |
| Error | `red-600` — unavailable services only |

**Colour is never the sole carrier of meaning.** The provider health dot pairs
with text. Error banners pair colour with an icon and a heading.

---

## 9. Design decisions

**Sessions in a rail, not a dropdown.** Session isolation is a stated
requirement. A rail makes it continuously visible that conversations are
separate; a dropdown hides the concept.

**Citations grouped, expandable, collapsed by default.** Six ungrouped chunks
from one episode dominate the answer and look broken. Grouping keeps the answer
primary while leaving every passage one click away. Collapsed by default
because the count is usually enough — the user opens them only when checking.

**Provider badge is ambient, not a control.** Model selection is deployment
configuration. A UI toggle would imply per-conversation switching, which the
architecture does not support — provider is recorded per session at creation.

**Declines are styled as answers, not errors.** Red-flagging a correct refusal
teaches users that the product is broken when it is behaving exactly as
designed. This is the single most consequential styling decision in the
product.

**Elapsed seconds during generation.** Local generation takes 10–30 seconds.
An indeterminate spinner at that duration reads as a hang. A counter reads as
work.

**No streaming.** Out of scope. The elapsed counter and the expectation-setting
message carry the wait instead. The provider interface returns a generator, so
this is a frontend-only change later.

---

## 10. What was deliberately not built

| Cut | Reason |
|---|---|
| Dark mode | Doubles the visual QA surface for no evaluated gain |
| Message editing / regeneration | Additional state machine; not required |
| Session renaming | Auto-titled from the first message; sufficient |
| Artifact editing | Viewer is read-only by design |
| Component library | Tailwind defaults are faster and add no dependency |
| Animations beyond the loading indicator | Principle 4 |
| Search across sessions | Valuable at scale; not at demo scale |
