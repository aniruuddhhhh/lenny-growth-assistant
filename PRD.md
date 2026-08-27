# PRD — The Lenny Growth Assistant

**Author:** Anirudh
**Version:** 1.0
**Status:** Implementation
**Engagement:** Forward-deployment for a product & growth team

---

## 1. Discovery brief

### 1.1 User and problem

**Primary user.** A product manager or growth lead at a Series A–C B2B SaaS
company, 2–6 years into the role, who owns a decision with real consequences —
a pricing change, an onboarding rework, a shift to a PLG motion, a first sales
hire.

**Secondary user.** A content marketer on the same team who needs to turn the
team's internal thinking into publishable writing.

**Job to be done.** *"Before I commit to this decision, show me what operators
who have already made it actually did — and let me check the source."*

**What they do today.** Three bad options:

1. Half-remember a Lenny's Podcast episode and paraphrase it from memory in a
   strategy doc. No provenance, and the memory is often wrong.
2. Open a 90-minute transcript and Ctrl+F. Slow, and it misses everything
   phrased differently from the search term.
3. Ask a general-purpose LLM. Gets a fluent, plausible, unattributable answer
   that cannot be defended in a review meeting.

**The pain this removes.** Not "getting an answer" — general LLMs already do
that. The pain is **unverifiable advice**. A PM cannot put a claim into a
strategy doc if they cannot say where it came from. This product's value is
that every claim is traceable to a specific episode, and that the assistant
says "the transcripts don't cover this" instead of inventing something.

That framing drives every technical decision below: grounding and citation are
load-bearing, and answer fluency is not.

### 1.2 Success metrics

**Primary (product).**
**Grounded-answer rate ≥ 90%.** Every assistant response must either (a) cite
at least one transcript chunk, or (b) explicitly decline for lack of coverage.
A response that does neither is a defect. This is instrumented at the code
level, not judged by eye: the `citations` table and the `NO_RELEVANT_CONTEXT`
path are both logged, and the rate is computable from logs at any time.

Chosen because it measures the one thing the product exists to do, and because
it is falsifiable — unlike "answer quality," which cannot be measured without
labelled data this engagement did not have.

**Secondary (product).**
Time-to-first-draft for a Ship 30-style essay: **under 3 minutes**, against a
manual baseline of roughly 2 hours (find episodes → skim → outline → draft).

**Operational.**
- Fresh clone → first grounded answer in **under 15 minutes** on a documented
  machine, following the README only. This metric is scoped to the **default**
  ingest (`INGEST_EPISODE_LIMIT=25`, ~11–12 min measured embed time on the
  documented machine) plus compose build/startup and one query — it does not
  cover a full-corpus ingest.
- **Full-corpus ingestion** (`--limit 0`, ~303 episodes) is a separate,
  unbounded one-time operation, not counted against the 15-minute budget.
  Measured throughput extrapolates to roughly 2–2.5 hours; see README "Known
  limitations" for the profiling this is based on and the open question about
  its cause.
- p95 chat latency under **20 s** on the local 3B model; under 8 s on cloud.

### 1.3 Assumptions

Recorded because the client brief was incomplete. Each is a real bet, and each
would be the first thing to re-check in a follow-up conversation.

| # | Assumption | If wrong |
|---|---|---|
| A1 | Transcripts in the linked repository are accurate. The system grounds answers in them but does not fact-check them. | The assistant faithfully reproduces a transcription error. Mitigation: citations let the user check the source. |
| A2 | This is an internal tool for trusted colleagues. No authentication or per-user access control is needed. | Auth becomes a prerequisite before any real deployment. Roughly a day of work. |
| A3 | Usage is low-concurrency — a handful of people, not hundreds. Single-instance deployment is sufficient. | Needs a queue in front of the model and connection pooling tuned properly. |
| A4 | English-language content only. | Retrieval quality drops; the embedding model would need swapping. |
| A5 | The evaluator has Docker and Ollama available, and a 3B-class local model is acceptable for demonstrating the local path. | Falls back to the cloud provider; documented in the README. |
| A6 | The corpus is static during a session. Refresh is an explicit CLI operation, not a background job. | Needs a scheduled ingestion worker. |
| A7 | "Ship 30 for 30 style" is defined by the public guide linked in the brief, since no internal style guide was provided. | The encoded principles in `skills/ship30.py` are swappable in one file. |

### 1.4 Scope choices

**Built.**

- Grounded conversational assistant over Lenny's Podcast transcripts, with
  multi-turn follow-ups and independent session context
- Inline citations resolving to specific episodes
- Explicit refusal when retrieval finds nothing relevant
- Ship 30 for 30 essay skill with principles encoded as a module
- Markdown and HTML/CSS artifact generation with an in-app sandboxed viewer
- Model configuration layer: Ollama (default, no keys) and Claude Agent SDK (cloud)
- PostgreSQL persistence for sessions, messages, citations, and artifacts
- One-command Docker Compose startup that works with an empty `.env`
- Structured JSON logging, deep health checks, and graceful degradation for
  every documented failure mode

**Deliberately excluded.**

| Excluded | Why |
|---|---|
| Authentication and multi-tenancy | Follows A2. Roughly a day of work that demonstrates nothing the brief grades. Documented as the first thing to add before real deployment. |
| Token streaming | Better UX, but not a grading criterion, and the loading-state design already communicates progress. Deferred, not forgotten — the provider interface returns a generator so streaming is a frontend change only. |
| Full-corpus ingestion | Default is 25 episodes (~11–12 min measured, revised down from an original 50/~2 min assumption once Phase 1 measured actual CPU embed throughput — see README "Known limitations"). `--limit 0` ingests the full ~303-episode corpus; the pipeline is unchanged at full scale, just slower. |
| Cross-encoder reranking | Marginal gain at k=6, and it would compete for the 4 GB of VRAM the local model needs. |
| Artifact editing and version history | The viewer is read-only. Editing is a product surface the brief did not ask for. |
| Cloud deployment | The brief specifies local deployment. Compose is the deliverable; a cloud topology is sketched in `architecture.md` but not built. |
| Automated answer-quality evaluation | Would require a labelled question set that does not exist. Substituted with the grounded-answer-rate instrumentation above, which is measurable today. |

The cuts are concentrated in areas the brief does not grade, and each one is
reversible without redesign.

---

## 2. Flows

### 2.1 Grounded question and answer

1. User opens the app; a session is created automatically.
2. User asks a product or growth question.
3. Backend embeds the query, runs a kNN search over `chunks` via pgvector,
   returns the top 6 above a similarity floor.
4. If nothing clears the floor, the system returns the no-answer response
   **without calling the model at all**. This is a code path, not a prompt
   instruction, so it cannot be talked around.
5. Otherwise the agent composes an answer constrained to the retrieved chunks
   and returns inline citation markers.
6. Message, citations, provider, model, and latency are persisted.
7. Follow-up questions reuse the session's message history; other sessions are
   unaffected.

### 2.2 Ship 30 essay

1. User asks for an essay on a topic already discussed in the session.
2. The skill runs three stages — outline, section-by-section expansion,
   assembly — because a 3B local model cannot hold a 1,250-word structure in a
   single generation.
3. Output is validated against the encoded constraints: word count in the
   1,150–1,350 band, heading and bullet density, bold-emphasis budget, presence
   of a concrete takeaway, at least one citation.
4. Delivered as a Markdown artifact in the viewer.

### 2.3 Artifact generation

1. User asks for a document, table, or rendered HTML snippet from the
   conversation.
2. The artifact skill emits typed content, persists it, returns an id.
3. The viewer opens beside the chat and renders it — Markdown through a
   sanitizing pipeline, HTML inside a sandboxed iframe with a restrictive CSP.
4. The chat remains usable while the artifact is open.

---

## 3. Acceptance criteria

1. **Given** an empty `.env` and no API keys, **when** the evaluator runs
   `docker compose up`, **then** the application starts and answers questions
   using the local model.
2. **Given** a question covered by the corpus, **when** the user asks it,
   **then** the answer cites at least one episode and the citation resolves to
   the correct transcript.
3. **Given** a question the corpus does not cover, **when** the user asks it,
   **then** the assistant declines and no model call is made.
4. **Given** two open sessions, **when** a user asks a follow-up in one,
   **then** the other session's context is not referenced.
5. **Given** a request for a Ship 30 essay, **when** it completes, **then** the
   output is 1,150–1,350 words, uses headings and bullets, and carries at
   least one citation.
6. **Given** an HTML artifact containing a script that attempts to reach the
   parent window or the network, **when** it renders, **then** both attempts
   fail and the parent application is unaffected.
7. **Given** Ollama is not running, **when** a message is sent, **then** the API
   returns a structured `OLLAMA_UNAVAILABLE` error and the UI shows an
   actionable message rather than failing silently.
8. **Given** the configured provider, **when** the user opens the app, **then**
   the active provider and model are visible in the interface.

---

## 4. Risks and trade-offs

**Hallucination.** The core risk. Mitigated in three layers: retrieval floor
with a hard code-level short-circuit on empty results, a system prompt
constrained to retrieved context, and citations that make any ungrounded claim
visible to the user. Residual risk: the model can still mis-attribute a claim
to the wrong retrieved chunk. Citations make this checkable but do not prevent
it.

**Local-model quality.** A 3B model on 4 GB of VRAM follows format instructions
less reliably than a frontier model, and produces noticeably weaker long-form
writing. This is why the essay skill is staged rather than single-shot. The
provider toggle exists partly so this gap can be demonstrated rather than
hidden — running the same question on both paths shows it directly.

**Latency.** Local generation runs at roughly 40 tokens/sec on the target
hardware. Chat responses land in a few seconds; the staged essay takes 60–90
seconds. Accepted for an internal tool. Streaming would improve perceived
latency and is the first UX addition to make.

**Cost.** The default path costs nothing — local model, local Postgres, local
embeddings. The cloud path is opt-in and metered by the operator's own API key.
No cost is incurred by simply running the system.

**Data leakage.** Transcripts are public and no user data leaves the machine on
the default path. On the cloud path, retrieved chunks and user questions are
sent to the provider — stated plainly in the README so an operator can make an
informed choice. No secrets in the repository; `.env` is gitignored from the
first commit.

**Unsafe artifact rendering.** Generated HTML is treated as untrusted. It runs
in an iframe with `sandbox="allow-scripts"` and deliberately **without**
`allow-same-origin`, which places it in an opaque origin — scripts execute but
cannot reach the parent DOM, cookies, or storage. A CSP injected into the
document blocks outbound network requests. Markdown is sanitized both
server-side at rest and client-side at render, with raw HTML passthrough
disabled. The full permit/block matrix is in `design.md`.

**Agent SDK versus local model.** The brief requires the Claude Agent SDK for
the agent layer and Ollama for the demo. The SDK drives Claude models, not
Ollama. Rather than route the SDK through a translation proxy — fragile,
particularly for tool-calling on a small local model — the system defines an
`AgentProvider` interface with two implementations sharing one tool registry
and one set of skills. The cost is that the local path does not get the SDK's
hooks, subagents, or session forking. For a demo constrained to 4 GB of VRAM,
reliability was worth more than feature parity. Rationale in full in
`architecture.md`.

---

## 5. Implementation plan

| Phase | Deliverable | Verification |
|---|---|---|
| 0 | Scaffold, Compose, health endpoints | `docker compose up` clean; `/health` returns 200 |
| 1 | Ingestion CLI with chunking and embedding | `chunks` table populated from 50 episodes |
| 2 | pgvector retrieval with citation assembly | Query returns 6 chunks with correct episode metadata |
| 3 | `AgentProvider` interface, Ollama implementation, messages endpoint | Grounded answer with citations via API |
| 4 | Claude Agent SDK provider, configuration toggle | `/api/config` reflects the active provider |
| 5 | Chat frontend with session management | Multi-turn conversation with citation chips |
| 6 | Artifact viewer with sandboxing | HTML artifact renders isolated beside chat |
| 7 | Ship 30 skill | Essay meets all encoded constraints |
| 8 | Tests and resilience states | All automated tests pass; failure banners verified manually |
| 9 | Fresh-clone verification | Clean machine, README only, working system |

---

## 6. What I would do next

Ordered by value to the client, not by effort:

1. **Streaming responses.** Largest perceived-quality gain for the least work.
2. **Answer-quality evaluation set.** 50 labelled question–source pairs would
   turn grounded-answer rate into a real quality metric rather than a
   compliance one.
3. **Scheduled ingestion.** Weekly pull of new episodes with content-hash-based
   incremental re-embedding — the plumbing already exists.
4. **Authentication.** Prerequisite for anything beyond an internal tool.
5. **Cross-encoder reranking.** Worth revisiting on hardware where VRAM is not
   the constraint.
