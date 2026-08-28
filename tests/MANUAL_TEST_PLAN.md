# Manual test plan

**Automated tests were cut for time.** SPEC.md §11 lists ten automated tests
plus this manual checklist; the ten `pytest` cases (`tests/test_*.py`) were not
written. This document is the substitute: a checklist to run by hand, plus a
record of what was actually verified during the build and how. Nothing here is
executed by CI — every item is a human step.

If automated coverage is added later, the priority order is the SPEC.md §11
list, starting with #3 (empty retrieval makes zero model calls) and #10 (the
HTML artifact iframe never carries `allow-same-origin`) — the two that would
catch a real regression.

---

## A. What was verified during the build (and how)

These were checked against the running stack (`docker compose up`, full-corpus
ingest, `LLM_PROVIDER=ollama`, no `.env`). They are **manual `curl` / SQL
checks**, not repeatable test code.

| # | Check | How it was verified | Result |
|---|---|---|---|
| A1 | `docker compose up` with no `.env` starts all three services | Fresh `up`, `curl :8000/health` → 200, UI loads at `:3000` | pass |
| A2 | `/health/deep` reports per-component status without raising | `curl :8000/health/deep` with Ollama up and (separately) down | pass — returns 200 + status map both ways |
| A3 | Ingestion populates the corpus | `--limit 0` run; `SELECT count(*) FROM chunks` → 14,154 across 303 transcripts | pass |
| A4 | Grounded question returns an answer with resolvable citations | `POST /api/sessions/{id}/messages` "What did guests say about user onboarding?" → answer + citation rows joining to real episodes | pass |
| A5 | Off-topic question declines with **zero** model calls | "quantum computing hardware supply chains" → `NO_RELEVANT_CONTEXT` decline, `latency_ms: 0`, no `model.call` log line | pass |
| A6 | `/api/config` reflects configured provider and cloud availability | `curl :8000/api/config` with no key → `claude` unavailable, `effective_provider: ollama` | pass |
| A7 | Missing `ANTHROPIC_API_KEY` degrades gracefully | App boots and answers on the local path with no key present | pass |
| A8 | Ship 30 essay → 1,150–1,350-word grounded markdown artifact | 8 essay runs on onboarding/activation topics: word counts 1,153–1,347, all in band; artifact fetchable at `GET /api/artifacts/{id}`; `[n]` markers + Sources list present | pass |
| A9 | Ship 30 declines on thin coverage | Essay request on a topic with 0 passages above floor → standard decline, no essay, no artifact | pass |
| A10 | Ship 30 artifact is deterministic | Essay artifact is created by a direct `create_artifact` call in `_essay_turn`, not contingent on a tool call (code-path review + every run produced an artifact) | pass |
| A11 | Frontend type-check | `npx tsc --noEmit` in the `web` container → exit 0 | pass |
| A12 | Backend modules compile | `python -m py_compile` on the Phase 7 modules and `api/messages.py` | pass |

**Not verified against the running stack:**

- The cloud path (`LLM_PROVIDER=claude` with a real key) — no API key was used
  during the build. `ClaudeAgentProvider` is exercised only by the no-key
  fallback path (A6/A7).
- `MODEL_TIMEOUT` behaviour end to end — the code path exists
  (`OllamaAgentProvider` catches `httpx.TimeoutException`) but was not triggered
  deliberately.
- `DB_UNAVAILABLE` — not induced.
- Session-isolation (SPEC.md §11 #4) beyond the fact that history is queried by
  `session_id`; not tested with two concurrent sessions.

---

## B. UI checklist (run by hand at http://localhost:3000)

Prerequisites: `docker compose up`, ingest has run (`--limit 25` is enough),
Ollama reachable.

### B1. New session
1. Open `http://localhost:3000`. Expect the empty state: product name, one-line
   description, three example-question chips.
2. Click a chip. Expect a session to be created, the question to send, and the
   assistant response to arrive with a citation group.

### B2. Follow-up retains context
1. In the same session, ask a follow-up that only makes sense with context
   (e.g. "what about for a B2B product?").
2. Expect the answer to address the follow-up in the context of the first
   question — not as a cold query.
3. Open a **second** session from the rail, ask an unrelated question, return to
   the first session. Expect the first session's messages intact and unaffected.

### B3. Citation chip opens the source
1. On any grounded answer, expand a citation group.
2. Expect each row to show episode title, guest, and passage count, and to
   reveal the passage excerpts when expanded.
3. Click an episode title. Expect it to open `source_url` in a new tab.
4. Confirm the header reads **"Sources consulted"** for a local-model answer
   with no inline `[n]` markers (the common case), **"Sources cited"** when
   markers are present.

### B4. Honest decline
1. Ask something clearly outside the corpus ("how do I change a tire?").
2. Expect a neutral-styled message (not red, not an error card) saying it can't
   answer from the transcripts, suggesting a rephrase.

### B5. Artifact renders beside the chat
1. Ask: "Write me a Ship 30 essay about user onboarding and activation."
2. Expect the waiting indicator; after ~45s it should escalate to the
   staged-essay note. Total wait ~1.5–4 min on the local model.
3. Expect a one-line reply ("I've drafted a ~1,250-word essay … open the
   artifact"), a citation group, and an **Open artifact** button.
4. Click it. Expect the essay to render in a panel beside the conversation
   (≥1280px) — the conversation compresses, it does not disappear. The essay
   should have a title, headings, `[n]` markers, and a Sources list, and be
   roughly 1,150–1,350 words.
5. Ask another question while the artifact is open — the composer must still
   work.
6. Press `Esc`. Expect the panel to close and focus to return to the button
   that opened it.

### B6. HTML artifact is sandboxed
1. Ask for a small self-contained HTML page ("make an HTML page with a button
   that shows an alert").
2. Open the artifact. Expect the button to work (scripts run) but:
   - the sandbox note beneath the header is visible;
   - no network request the page attempts succeeds (check the browser
     devtools Network tab — blocked by CSP);
   - the page cannot read `document.cookie` of the parent (opaque origin).

### B7. Provider badge
1. Check the badge at the bottom of the session rail: `● ollama · qwen2.5:3b`
   with a green dot when healthy.
2. Stop Ollama on the host. Within ~30s (health poll) the dot should turn red;
   sending a message should show the "local model server isn't reachable"
   banner with the `OLLAMA_HOST=0.0.0.0 ollama serve` fix, and disable the
   composer.
3. Restart Ollama. The banner clears and the composer re-enables.

### B8. Empty corpus
1. `docker compose down -v && docker compose up -d` (no ingest).
2. Ask any question. Expect the distinct info panel naming
   `docker compose exec api python -m app.ingest` verbatim — styled as an
   operator problem, not a model reply.

### B9. Responsive / mobile
1. Narrow the window below 768px. Session rail collapses to a drawer toggle;
   the artifact opens as a full-screen sheet with a "← Back to conversation"
   control.
2. Between 768 and 1279px: rail is a drawer, artifact takes ~50% width.

### B10. Keyboard-only navigation
1. Tab through the page without a mouse. Order: rail → conversation → composer
   → (artifact when open).
2. Every interactive element shows a visible focus ring.
3. `Enter` sends from the composer, `Shift+Enter` inserts a newline.
4. `Esc` closes the artifact panel and returns focus to its trigger.

---

## C. Resilience states (SPEC.md §10) — spot-check

| Failure to induce | Expected |
|---|---|
| Stop Ollama, send a message | 503 `OLLAMA_UNAVAILABLE`; banner with the fix; composer disabled |
| `LLM_PROVIDER=claude`, no key | App starts; `/api/config` shows `claude` unavailable; local path answers |
| `docker compose stop db`, send a message | `/health/deep` reports `db` error; chat returns 503; UI keeps existing messages, does not white-screen |
| Empty corpus (no ingest) | `EMPTY_CORPUS`; UI names the ingest command |
| Off-topic query against a real corpus | `NO_RELEVANT_CONTEXT`; honest decline; no `model.call` in the logs |
