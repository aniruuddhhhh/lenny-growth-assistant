# architecture.md — The Lenny Growth Assistant

> **Status note.** Sections marked ✅ describe code that exists and has been
> verified. As of Phase 9 every section has been reconciled against the shipped
> implementation — there are no remaining ⏳ (not-yet-built) sections. The floor
> calibration in §5 and the observability events in §9 were corrected in this
> pass to match the code.

---

## 1. System overview

Three processes and one host dependency.

```
┌──────────────────────────────────────────────────────────────┐
│  Docker Compose network                                      │
│                                                              │
│   ┌───────────┐        ┌──────────────────────────────┐      │
│   │   web     │ ─HTTP─▶│           api                │      │
│   │ Next.js   │        │  FastAPI                     │      │
│   │  :3000    │◀───────│  :8000                       │      │
│   └───────────┘        │                              │      │
│                        │  ┌────────────────────────┐  │      │
│                        │  │ AgentProvider (ABC)    │  │      │
│                        │  │  ├ OllamaAgentProvider │──┼──────┼──▶ Ollama
│                        │  │  └ ClaudeAgentProvider │──┼──────┼──▶ Anthropic API
│                        │  └────────────────────────┘  │      │    (optional)
│                        │  ┌────────────────────────┐  │      │
│                        │  │ retrieval  │ ingest    │  │      │
│                        │  │ skills     │ artifacts │  │      │
│                        │  └────────────────────────┘  │      │
│                        └──────────────┬───────────────┘      │
│                                       │ SQL                  │
│                        ┌──────────────▼───────────────┐      │
│                        │  db — pgvector/pgvector:pg16 │      │
│                        └──────────────────────────────┘      │
└──────────────────────────────────────────────────────────────┘
                                       │
                              host: Ollama :11434
```

**Ollama runs on the host, not in Compose.** Containerising it would require
`nvidia-container-toolkit` and GPU passthrough configuration on every
evaluator's machine. Reaching a host process over `host.docker.internal` costs
one line of configuration instead.

---

## 2. Component boundaries ✅

Each package owns one concern and depends only on what sits below it.

| Package | Responsibility | Must not |
|---|---|---|
| `api/` | HTTP contracts, validation, error envelopes | Contain retrieval, prompt, or model logic |
| `agent/` | Provider abstraction, tool registry, agent loop | Know about HTTP or the ORM |
| `skills/` | Ship 30 essay, artifact emission | Call a model provider directly — it receives one |
| `retrieval/` | Embedding, kNN, floor enforcement, citation assembly | Know which model will consume the results |
| `ingest/` | Fetch, chunk, embed, index, refresh | Be reachable from the request path |
| `db/` | Models and session management | Contain business logic |

The rule that matters: **`retrieval/` does not know which provider will consume
its output, and `agent/` does not know how retrieval works.** That boundary is
what allows two provider implementations to share one grounding pipeline
without duplicating it.

---

## 3. Database schema ✅

PostgreSQL 16 with the `vector` extension. One Alembic migration creates all six
tables; ingestion populates the first two and the request path populates the
rest. Migrations run automatically on **API startup** (`main.py` lifespan) and
again at the start of every ingest, so a fresh `docker compose up` has a valid
schema before the first request — the cold path is `EMPTY_CORPUS`, not a
missing-table error. Startup migration failure is non-fatal: the API still
serves, and `/health/deep` reports `db: uninitialized` with the ingest command
to run.

### transcripts
| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `episode_slug` | text | Unique. Stable identifier from the source repo. |
| `title`, `guest` | text | Parsed from the transcript header |
| `source_url` | text | Public episode URL, surfaced in citations |
| `source_path` | text | Path within the source repository |
| `content_hash` | text | Drives incremental refresh |
| `ingested_at` | timestamptz | |

### chunks
| Column | Type | Notes |
|---|---|---|
| `id` | uuid | PK |
| `transcript_id` | uuid | FK → transcripts, cascade |
| `chunk_index` | int | Position within the episode; used for citation ordering |
| `content` | text | |
| `token_count` | int | |
| `embedding` | vector(384) | bge-small-en-v1.5 |

`CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops);`

### sessions
`id`, `title`, `provider`, `model`, `metadata jsonb`, `created_at`,
`updated_at`. Provider and model are recorded **per session**, so a conversation
carries the record of which model produced it.

### messages
`id`, `session_id` FK, `role` (`user` | `assistant` | `tool`), `content`,
`provider`, `model`, `latency_ms`, `token_count`, `created_at`.

### citations
`id`, `message_id` FK, `chunk_id` FK, `rank`, `score`. The join table that makes
grounding auditable: any assistant message can be traced to the exact chunks
that produced it, with the similarity score that admitted each one.

### artifacts
`id`, `session_id` FK, `message_id` FK, `type` (`markdown` | `html`), `title`,
`content`, `created_at`.

**Why citations is a table rather than a JSON column.** Grounded-answer rate is
the primary product metric. As a table it is a `GROUP BY` away; as embedded
JSON it would need parsing to compute. The metric shaped the schema.

---

## 4. Ingestion flow ✅

```
git clone/pull ──▶ parse ──▶ chunk ──▶ embed (CPU) ──▶ upsert ──▶ index
```

1. **Fetch.** The source repository is cloned into a persistent volume and
   pulled on subsequent runs rather than re-cloned.
2. **Parse.** Transcripts are speaker-turn dialogue with `Speaker (timestamp):`
   headers. One regex covers both `HH:MM:SS` and `MM:SS` variants and handles
   301 of 303 files. The 2 outliers — one without timestamps, one with a
   bracket-prefixed variant — fall through to paragraph-boundary chunking
   automatically.
3. **Chunk.** Speaker turns are merged to approximately 500 tokens with 75
   tokens of overlap. A single turn is split internally only if it alone exceeds
   the budget, and then at sentence boundaries. **Chunks never cut
   mid-sentence** — a fragment quoted in a citation must be readable on its own.
4. **Embed.** `BAAI/bge-small-en-v1.5` via fastembed, CPU only.
5. **Upsert.** `content_hash` per transcript. Unchanged files are skipped;
   changed files have their chunks replaced. This is the refresh mechanism —
   re-running ingestion is idempotent and incremental.

**Default corpus is 25 episodes** (`INGEST_EPISODE_LIMIT`). `--limit 0` ingests
the full ~303. See §10 for why the default is bounded.

### Capped-corpus selection is stride-sampled, not the first N — scope decision

`--limit N` does **not** take the first `N` episodes of the alphabetically
sorted list. That confined the corpus to slugs A–C (the 25-episode run ended at
`camille-ricketts`), so every question about a well-known guest later in the
alphabet returned a *correct* `NO_RELEVANT_CONTEXT` decline that an evaluator
reads as the product failing.

Selection instead **strides** the sorted list: `stride = ⌊total / N⌋`, then take
`episode_dirs[::stride][:N]`. On the same budget the corpus spans A–Z. It stays
fully deterministic (same sorted input, same output) and involves no editorial
curation of which episodes are "important" — the only input is the alphabetical
order already there. `--limit 0` (full corpus) is unaffected.

This is a **scope decision to keep a bounded demo corpus representative**, not a
product default — a production ingest would take everything (`--limit 0`) and
the question would not arise.

### Known duplicates in the source corpus

The transcript repo ships **two near-duplicate episode pairs** — same body text,
different frontmatter and directory name:

| Pair | Relationship |
|---|---|
| `andy-raskin` / `andy-raskin_` | Identical title, guest, and YouTube URL; byte-identical transcript. A straight duplicate. |
| `april-dunford` / `april-dunford-20` | Two genuinely different episodes (positioning vs. sales pitch), but the same transcript file was placed in both directories — the `-20` frontmatter is right, its body is wrong. |

Ingestion does not deduplicate these (each has a distinct `episode_slug` and
`content_hash`), so the corpus holds 94 duplicated chunk rows (35 + 59). The
retrieval layer handles it instead: `search()` over-fetches `top_k × 3`
candidates, drops content duplicates, and trims to `top_k`, so the model always
sees `k` distinct passages (§5).

A third pair, `benjamin-lauzier` / `benjamin-mann`, shares a **title** but has
different bodies (the `benjamin-mann` directory carries Lauzier's title over a
different interview). Content dedup correctly leaves both in play.

### Why fastembed rather than sentence-transformers

`sentence-transformers` pulls in PyTorch, which pulls CUDA wheels — hundreds of
megabytes for a model that must run on CPU anyway, since all 4 GB of VRAM is
reserved for the language model. fastembed runs the same model through ONNX with
no torch dependency. Same weights, materially smaller image.

---

## 5. Retrieval and grounding ✅

```
query ──▶ embed ──▶ corpus check ──▶ kNN (pgvector) ──▶ floor ──▶ citations
                          │                                │
                    EMPTY_CORPUS                     NO_RELEVANT_CONTEXT
```

`k = 6`. Deliberately low: the local model has an 8192-token context, and small
models degrade sharply as context grows. Six chunks at ~450 tokens leaves room
for history and instructions.

### Two distinct empty states

These are separate error codes because they require opposite user actions.

| Condition | Code | Message to user |
|---|---|---|
| Zero chunks in the database | `EMPTY_CORPUS` | The knowledge base is empty — run the ingestion command |
| Corpus present, nothing above floor | `NO_RELEVANT_CONTEXT` | The transcripts do not cover this |

Collapsing them would tell an evaluator who has not yet ingested that Lenny's
Podcast never discussed product-market fit. Corpus presence is checked with a
cheap `COUNT` before the kNN query runs.

### Floor calibration — measured, not guessed

Cosine similarity (`1.0 - cosine_distance`). Re-calibrated 2026-08-27 with the
BGE query-instruction prefix applied to queries, five probes per class:

| Class | Example | Top-1 range |
|---|---|---|
| On-topic (covered) | "How should I approach a pricing change for our B2B SaaS product" | 0.71 – 0.74 |
| Adjacent, uncovered | "What accounting software should a small nonprofit use" | 0.63 – 0.73 |
| Off-topic | "How does compound interest work on a savings account" | 0.54 – 0.67 |

`RETRIEVAL_SIMILARITY_FLOOR = 0.70`. The on-topic floor (0.71) sits only ~0.04
above the off-topic ceiling (0.67), and the adjacent-uncovered class straddles
the line. 0.70 is chosen to keep **false passes near zero** — a
fabricated-looking grounded answer is worse than a decline — at the cost of
occasionally declining a genuinely-covered question phrased tersely. An earlier
calibration (floor 0.60) was invalidated: its off-topic probes were short
keyword fragments, which embed very differently from the natural-language
questions users type. See README "Known limitations" for the full table and the
workaround (rephrase more specifically).

**Grounding is enforced in code, not by prompt.** When retrieval returns nothing
above the floor, the request short-circuits to the no-answer response and
**makes zero model calls**. A prompt instruction can be talked around; a code
path returning before the model is invoked cannot.

### Structural limitation of a single global floor

The on-topic floor (0.71) sits only ~0.04 above the off-topic ceiling (0.67),
and the adjacent-uncovered band overlaps both. A single global threshold can
reliably separate *"nothing like this exists in the corpus"* from everything
else, but **cannot** separate *"this specific narrow topic is not covered"* from
a genuine match — full-sentence queries all regress toward the corpus centroid
because the corpus is one genre (people talking conversationally about product
and growth).

This is a property of the mechanism, not a defect. **Citations are the
mitigation**: the user sees which episodes produced the answer and judges
relevance themselves. Retrieval filters the coarse case; the interface handles
the fine one.

This scopes the primary metric precisely. **Grounded-answer rate measures
compliance — every answer either cites or declines — not relevance.** It is
honest and computable; it is not a quality guarantee.

### Result deduplication

The source corpus contains near-duplicate episode pairs (§4). A raw kNN can
return the same passage two or three times under different episode slugs. So
`search()` requests `top_k × 3` candidates, discards content duplicates
(whitespace-normalised), and returns the first `top_k` distinct passages —
re-ranked `1..k`. The model always sees `k` distinct sources.

### Citation source labelling

A citation is only a *citation* when the answer text points at it. The API
distinguishes two cases (`MessageOut.citations_source`, derived on read):

- **`markers`** — the answer contains `[n]` markers matching attached chunks.
  Render as **"Sources cited"**.
- **`fallback`** — the model produced no usable markers (common with the 3B
  local model); the attached chunks are what it was *given*, not what it
  pointed at. Render as **"Sources consulted"** — never call these citations.

### Citation rendering — Phase 5 requirement (record now)

The frontend must **group citations by episode, not by chunk**. A legitimate
query can return all `k` chunks from one episode; rendering that title `k` times
reads as a bug. Show each episode once, with its chunk count and top score,
expandable to the individual excerpts. The `citations` array carries
`episode_slug`, so grouping is a client-side concern — the API shape does not
change.

### BGE query instruction prefix

BGE retrieval models are trained with an instruction prefix on queries but not
passages, and fastembed's `query_embed()` / `passage_embed()` / `embed()` all
resolve to identical behaviour for this model (confirmed by reading the package
source). So `ingest/embed.py::embed_query` (called from `retrieval/search.py`)
prepends the prefix
(`"Represent this sentence for searching relevant passages: "`) to the query
string itself before embedding; chunks are embedded without it at ingest.

It was added during the 2026-08-27 calibration pass. It barely moved the score
bands — consistent with fastembed's note that v1.5 has low prefix dependence —
so the floor above was re-measured with it in place rather than treated as a
separate correction. Settling whether it is a net gain needs a labelled
evaluation set this engagement did not have.

---

## 6. Agent routing and the model toggle ✅

### The requirement conflict

The engagement brief requires the agent layer to be built on the Claude Agent
SDK, and separately requires the demo to run on Ollama. The Agent SDK drives
Claude models. It does not drive Ollama.

Routing the SDK through an Anthropic-format translation proxy was rejected:
tool-calling fidelity through a translation layer into a 3B quantised model is
the least predictable part of an already tight build, and a failure there would
be invisible until it produced a wrong answer.

### The resolution

```
                    ┌─────────────────────────┐
                    │   AgentProvider (ABC)   │
                    │  run(messages, tools)   │
                    └────────┬────────────────┘
                    ┌────────┴────────┐
        ┌───────────▼──────┐   ┌──────▼──────────────┐
        │ OllamaAgentProv. │   │ ClaudeAgentProvider │
        │ hand-rolled loop │   │ Claude Agent SDK    │
        │ zero keys        │   │ ANTHROPIC_API_KEY   │
        └──────────────────┘   └─────────────────────┘
                    └────────┬────────┘
                    ┌────────▼────────────────┐
                    │  shared tool registry   │
                    │  shared skill modules   │
                    │  shared retrieval       │
                    └─────────────────────────┘
```

Both implementations satisfy one interface and consume one tool registry and one
set of skills. Only the loop differs.

**What this costs.** The local path does not get the Agent SDK's hooks,
subagents, or session forking. On hardware where the local model is a 3B
quantised model, those features would be unusable anyway. Predictability was
worth more than feature parity. The cloud path is deliberately thin too:
`ClaudeAgentProvider` runs a single constrained `query()` turn over
already-retrieved context, with every built-in tool (Bash, Read, Write, …)
disallowed and `setting_sources=[]` so it never loads this repo's `CLAUDE.md`.
Grounding still happens in the orchestrator before either provider is called.

**No Node.js in the image.** SPEC.md §13 warned that the Python Agent SDK spawns
the Claude Code CLI and would need Node installed. Verified 2026-08-27: modern
`claude-agent-sdk` (0.2.x) bundles a native Claude Code binary in the
linux/amd64 wheel — `pip install claude-agent-sdk` in `python:3.11-slim` is
sufficient, no `nodejs` apt package. The Dockerfile is unchanged apart from the
new pip dependency.

**On the shared registry.** The `ToolRegistry` (`search_transcripts`) is passed
to both providers' `run()`. The Ollama loop invokes it directly; the thin cloud
turn does not lean on it (context is pre-retrieved), but the interface and the
seam are shared — exposing the registry to the SDK as in-process MCP tools is a
later change, not a rebuild.

### Toggle behaviour

`LLM_PROVIDER=ollama|claude`, read at startup. Surfaced at `GET /api/config`
(`provider` = configured, `effective_provider` = what actually answers,
`fallback_active`, and a per-provider `available` + `detail` map), shown as a
badge in the interface, and recorded per session in the database.

**Fallback:** if `LLM_PROVIDER=claude` and no usable key is present, the
application does not fail to start. `/api/config` reports `claude` unavailable
with the reason, `effective_provider` becomes `ollama`, a `provider.fallback`
warning is logged on each request, and the local path serves the answer.
**Degraded, never dead** — an evaluator with no Anthropic key still gets a fully
working product. A key that is present but *rejected* (bad key, API down) is a
different case: `/api/config` shows `claude` available, and the failed call
returns a structured `CLOUD_UNAVAILABLE` / `CLOUD_KEY_MISSING` 503 with the
session preserved.

---

## 6A. Skills: the Ship 30 essay ✅ (Phase 7)

Both providers consume the same skill modules. The Ship 30 essay (`skills/ship30.py`)
is the one that needs its own orchestration, for two reasons.

### The principles are a module, not a prompt string

`skills/ship30_principles.py` holds the writing style as a tuple of `Principle`
objects — `key`, `name`, an imperative `prompt_line`, the `stages` it applies to
(`outline` / `section` / `assembly`), and an optional `checker`. `guidance_for(stage)`
assembles the relevant lines into that stage's system prompt; `check_essay(text)`
runs the checkers. Swapping the style (PRD.md assumption A7) is editing one file,
and each rule is independently importable and assertable.

Per the Phase 7 ruling, the output checks are deliberately small: a word-count
band (1,150–1,350) and a "carries a citation marker" check. Heading-density and
bold-budget checks were dropped — structure is guaranteed by the assembler, not
policed after the fact.

### Staged generation

A 3B model cannot hold a coherent ~1,250-word structure in one generation, so the
skill runs:

1. **`plan_outline`** → a title, a hook, and 3–5 one-idea section headings. The
   model hook is kept only if it reads like writing; if it is too short, ends
   mid-sentence, or shares a 9-word run with any excerpt (a paste), a
   deterministic template hook replaces it. Unparseable output falls back to a
   fixed outline.
2. **`expand_section`** (once per heading, plus a takeaway) → ~195 words each. Each
   call sees a *rotating window* of 4 excerpts, not all 10, so sections draw on
   different material and each prompt stays small. One retry on an empty/short
   return, then a framed fallback paragraph.
3. **`assemble`** → stitch under the headings, append a Sources list, enforce the
   word band (one grow pass on the thinnest section if short; deterministic
   sentence-trimming if long), attach the retrieved chunks as citations.

Per-stage latency is logged (`skill.ship30.stage`, `skill.ship30.done`). On the
target hardware a run is ~1.5–4 min depending on load — above the PRD's 3-minute
aspiration but within the "local generation is slow, streaming is the first
addition" trade-off already documented in §5 there.

### The artifact is deterministic

The essay always becomes a markdown artifact via a direct `create_artifact` call
in the orchestrator (`api/messages.py::_essay_turn`). It does **not** depend on
the model emitting an `emit_artifact` tool call — qwen2.5:3b's tool-calling is
unreliable and the artifact viewer is a graded deliverable. `emit_artifact`
remains for the ad-hoc HTML case.

### Routing and the coverage gate

`looks_like_essay_request()` is a keyword match, run before retrieval so a deictic
request ("an essay about that") can retrieve against the topic discussed earlier
in the session. Essays pull a wider retrieval (k=10) but the **same** similarity
floor. If fewer than 4 distinct passages clear the floor, the skill declines
honestly rather than pad a thin essay from one passage — the grounding rule from
§5 applies to essays too.

### Known limitation: 3B prose quality

The scaffolding is deterministic and correct; the prose is at the ceiling of a
3B model. Observed across build-time essay runs:

- **Invented specifics** — a date, a percentage, or a company name not in the
  excerpts (e.g. "Pro Co-Pilot", hallucinated from transcript mentions of
  "co-pilot"). The section prompt forbids it; the model still does it
  occasionally.
- **Light misattribution** — a claim assigned to the wrong guest.
- **Garbled sentences** carried over from transcript phrasing.
- **Topic drift in the outline** — the planner has produced a section heading on
  a topic that does **not** appear in the retrieved passages, which the
  expansion stage then has to fill from unrelated excerpts. Observed; not
  currently detected or rejected.
- **Verb-first section openings** — a stripped `[1] source: "…"` paste prefix
  could decapitate the first sentence. This one *is* handled:
  `_clean_prose` drops a leading fragment that starts mid-clause.

Citations make every claim checkable — the PRD.md §4 residual-risk position —
and the provider toggle lets the same request run on Claude for comparison. The
word-band and has-citation checks are enforced; the drift and hallucination
above are logged (`skill.ship30.*`) but not gated.

---

## 7. API surface ✅ (artifacts endpoint landed in Phase 6)

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness. 200 whenever the process is up. |
| GET | `/health/deep` | Per-component status: `db`, `ollama`, `embeddings`, `cloud_llm`. Returns 200 with a status map; never raises. |
| GET | `/api/config` | Active provider, model, provider availability |
| POST | `/api/sessions` | Create |
| GET | `/api/sessions` | List |
| GET | `/api/sessions/{id}` | Detail with message history |
| DELETE | `/api/sessions/{id}` | |
| POST | `/api/sessions/{id}/messages` | Chat. Returns message, citations, artifact id if produced. |
| GET | `/api/sessions/{id}/messages` | History |
| GET | `/api/artifacts/{id}` | Artifact content |

`/health` and `/health/deep` are separate because they answer different
questions. Liveness must never depend on a database round-trip, or a slow query
gets a healthy container restarted. Diagnostics must check everything.

### Error envelope

```json
{ "error": {
    "code": "OLLAMA_UNAVAILABLE",
    "message": "Local model server is not reachable.",
    "detail": "Connection refused to http://host.docker.internal:11434",
    "request_id": "01J..."
}}
```

Codes: `EMPTY_CORPUS`, `NO_RELEVANT_CONTEXT`, `OLLAMA_UNAVAILABLE`,
`MODEL_TIMEOUT`, `CLOUD_KEY_MISSING`, `CLOUD_UNAVAILABLE`, `DB_UNAVAILABLE`,
`SESSION_NOT_FOUND`, `ARTIFACT_NOT_FOUND`, `VALIDATION_ERROR`.
(`CLOUD_UNAVAILABLE` extends SPEC.md §6's list — a key that is present but
rejected, or the Anthropic API being unreachable, is distinct from no key at
all. `ARTIFACT_NOT_FOUND` was added in Phase 6.)

Every request and response body is a Pydantic model. `request_id` appears in
both the envelope and every structured log line for that request, so a user
reporting an error hands you the key to its full trace.

---

## 8. Security ✅ (artifact viewer built in Phase 6)

### Generated HTML is untrusted

It is produced by a language model from user-influenced input. It is treated
exactly as third-party code would be.

```jsx
<iframe
  sandbox="allow-scripts"      /* deliberately WITHOUT allow-same-origin */
  srcDoc={withCSP(content)}
  referrerPolicy="no-referrer"
/>
```

`allow-scripts` without `allow-same-origin` places the frame in an **opaque
origin**. Scripts execute — so a demonstrated artifact is genuinely interactive
— but they cannot read the parent DOM, cookies, or storage. **Specifying both
flags together defeats the sandbox entirely**, because the frame can then reach
up and remove its own `sandbox` attribute. This is the single detail that makes
the mechanism work rather than merely appear to.

A CSP is injected into the document head:

```
default-src 'none'; style-src 'unsafe-inline'; img-src data:; script-src 'unsafe-inline';
```

`default-src 'none'` blocks all outbound network requests from the artifact. A
generated snippet cannot exfiltrate conversation content to a remote endpoint,
nor load a remote script.

| Capability | HTML artifact | Markdown artifact |
|---|---|---|
| Inline CSS | permitted | permitted (sanitized subset) |
| Inline JS | permitted, opaque origin | blocked |
| Outbound network | blocked by CSP | blocked |
| Parent DOM / cookies / storage | blocked (no `allow-same-origin`) | n/a |
| Remote images | blocked (`img-src data:`) | blocked |
| Raw HTML passthrough | n/a | blocked (`rehype-raw` disabled) |
| Form submission | blocked (no `allow-forms`) | n/a |
| Top-level navigation | blocked (no `allow-top-navigation`) | n/a |

Markdown is sanitized twice: server-side before storage, so the database never
holds hostile content, and client-side at render via `rehype-sanitize` with raw
HTML disabled.

### Secrets

`.env` is gitignored from the first commit. `.env.example` carries no values.
Nothing is logged that contains a key. The default configuration requires no
credentials at all.

### Data egress

On the default local path, no data leaves the machine. On the cloud path,
retrieved transcript chunks and user questions are sent to the provider. This is
stated in the README so an operator makes an informed choice rather than
discovering it.

---

## 9. Observability ✅

Structured JSON logs via `structlog` (`app/logging.py`). The HTTP middleware in
`main.py` binds `request_id` and `path` to the context for every request;
`session_id` / `provider` / `model` appear on the events where they are known.

| Event | Fields (representative) | Diagnoses |
|---|---|---|
| `retrieval.query` | query, k, top_score, n_results, n_before_floor, floor, passed_floor, latency_ms | Retrieval failures, floor tuning |
| `model.call` | provider, model, prompt_tokens, completion_tokens, tool_calls, latency_ms | Model performance and cost |
| `model.error` / `api.error` | code, detail | Provider outages; all other app errors (DB included) route through `api.error` |
| `chat.answer` / `chat.decline` | session_id, message_id, citations, citations_source, tool_calls, reason | Answer vs. honest-decline outcomes; grounded-answer rate |
| `artifact.render` | type, bytes, kind (`ship30` for essays), word_count, violations | Artifact + essay output |
| `skill.ship30.stage` / `.repair` / `.done` | stage, heading, words, latency_ms, word_count, repair_passes, violations, stage_latencies_ms | Per-stage essay generation |
| `skill.ship30.hook_replaced` / `.outline_unparsed` / `.section_short` / `.declined` | reason, chunks | 3B degradation on the essay path |
| `tool.call` | tool, args, result_chars | Tool-registry activity |
| `provider.fallback` | requested, using, reason | `LLM_PROVIDER=claude` with no usable key |
| `ingest.progress` | episode, chunks, status | Ingestion runs |
| `startup.migrations` | status, detail | Schema migration on API boot |

There is no dedicated `db.error` event — database failures raise `AppError`
(`DB_UNAVAILABLE`) and are logged by the central handler as `api.error`, and
`/health/deep` reports the component state.

`retrieval.query` logging `top_score` and `passed_floor`, plus
`chat.answer`/`chat.decline` carrying the citation outcome, is what makes
grounded-answer rate computable from logs alone, without instrumenting the
application further.

### Resilience matrix

| Failure | Behaviour |
|---|---|
| Ollama not running | 503 `OLLAMA_UNAVAILABLE`; UI banner naming the fix |
| `ANTHROPIC_API_KEY` absent | Cloud marked unavailable; toggle disabled; local path unaffected |
| Model timeout | 504 `MODEL_TIMEOUT`; session preserved |
| Empty corpus | `EMPTY_CORPUS`; UI names the ingest command |
| Nothing above floor | `NO_RELEVANT_CONTEXT`; honest decline; zero model calls |
| Database unreachable | `/health/deep` → `db: error`; 503 on chat; UI degrades, does not blank |
| Schema not initialised (startup migration failed) | `/health/deep` → `db: uninitialized`; UI banner names the ingest command; distinct from "unreachable" |

---

## 10. Deployment topology

### Local — the delivered configuration ✅

`docker compose up` with **no `.env` file present at all**. Compose's optional
`env_file` syntax (`required: false`) is used so a fresh clone — where `.env` is
gitignored and therefore absent — starts successfully. This requires Docker
Compose v2.24.0 or later; the version verified against is stated in the README.

Host prerequisites: Docker Desktop, and Ollama with `OLLAMA_HOST=0.0.0.0` so it
accepts connections from the container. On Windows this is set with `setx` and
requires a full restart of the Ollama process, not a shell export. `extra_hosts:
host.docker.internal:host-gateway` is retained in the compose file — redundant
on Docker Desktop, necessary on Linux, and portability is worth one line.

### Measured ingestion cost, and why the default corpus is bounded ✅

Profiling a 47-chunk episode:

| Stage | Time |
|---|---|
| parse | 0.00 s |
| chunk | 0.43 s |
| **embed** | **33.46 s** |
| insert | 0.08 s |

Embedding is ~98% of ingestion time. Investigation findings:

- A single ~488-token chunk takes 0.77 s. A batch of 47 takes 32.75 s — **batching
  produces no speedup at this sequence length.** A synthetic control of equal
  total length reproduced it, ruling out content-specific effects.
- Pinning ONNX thread count (12 / 6 / auto) changed nothing (31–36 s throughout).
- The container sees all 12 host cores (`nproc` = 12), so this is not a
  virtualisation CPU cap. Observed utilisation stayed at 200–425%.
- fastembed loads `qdrant/bge-small-en-v1.5-onnx-q`, the **int8-quantised**
  variant, and its registry offers no fp32 alternative under that name.

**Hypothesis, explicitly unconfirmed:** int8 kernels depend on VNNI CPU
instructions for their speed advantage, which may not be reliably exposed
through Docker Desktop's virtualisation layer — potentially making the
"optimised" quantised path slower than fp32 would be. This could not be
A/B tested because no fp32 variant is registered under that model name. It is
recorded as a hypothesis, not a finding.

**Consequence for deployment:** the default corpus is 25 episodes
(~11 minutes of one-time ingestion). Full-corpus ingestion via `--limit 0`
extrapolates to roughly 2–2.5 hours and is documented as an unbounded one-time
operation, not part of the setup budget.

Two candidate optimisations were considered and rejected. Reducing chunk size
from 500 to 300 tokens would cut embedding time roughly proportionally, but it
fragments speaker turns — trading retrieval quality, the product's core value,
for setup speed. Switching embedding models was out of scope with the floor
already calibrated against this one.

### Cloud — designed, not built

Out of scope: the brief specifies local deployment. The path, for a client
engineer picking this up: `db` → managed Postgres with pgvector; `api` →
container host with the image unchanged; `web` → static host or the same
container host; local model → either a GPU instance running Ollama, or
`LLM_PROVIDER=claude` with a key. Ingestion becomes a scheduled job rather than
a manual command. No application code changes; the provider interface and
configuration layer already accommodate all of this.

---

## 11. What a client engineer should change first

Ordered by value, not effort.

1. **Streaming responses.** Largest perceived-quality gain available. The
   provider interface already returns a generator, so this is a frontend change.
2. **A labelled evaluation set.** Fifty question–source pairs would turn
   grounded-answer rate from a compliance metric into a quality one, and would
   let the BGE prefix question in §5 finally be settled with evidence.
3. **Authentication.** Prerequisite for anything beyond an internal tool.
4. **Scheduled ingestion.** Content-hash incremental refresh already exists; it
   needs a scheduler, not new logic.
5. **Re-examine embedding throughput** on non-virtualised hardware, to confirm
   or kill the VNNI hypothesis in §10.
