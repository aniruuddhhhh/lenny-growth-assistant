# Lenny Growth Assistant — Build Spec

**Purpose:** this is the spec you hand to Claude Code. Put it at the repo root as
`SPEC.md` and start your session with:

> Read SPEC.md. Do not write any code yet. Summarise the architecture back to me
> in 10 bullets, list anything ambiguous, and tell me which phase you'd start
> with. Then stop.

Verify the summary before letting it build. If it misunderstands the provider
split, fix that before a single line is written.

---

## 0. Hard constraints — do not violate

| Constraint | Value | Why |
|---|---|---|
| Host machine | 16 GB RAM, GTX 1650 (**4 GB VRAM**) | Caps local model to ~3B class |
| Ollama | Runs on the **host**, not in Docker | Avoids nvidia-container-toolkit setup |
| Default local model | `qwen2.5:3b` (q4_K_M, ~1.9 GB) | Fits VRAM with 8k context |
| Fallback local model | `llama3.2:3b` | If Qwen tool-calling misbehaves |
| Embeddings | `BAAI/bge-small-en-v1.5`, 384-dim, **CPU only** | Keep all 4 GB VRAM for the LLM |
| Zero-key startup | `docker compose up` with **no API keys** must fully work | Evaluator runs it before reading anything |
| Corpus | 50 episodes by default, `--limit` flag | Keeps ingest under ~2 min |
| Secrets | Never committed. `.env` in `.gitignore` from commit #1 | Explicit grading criterion |

**VRAM budget:** qwen2.5:3b q4 weights ≈ 1.9 GB + KV cache at `num_ctx=8192`
≈ 0.4 GB ≈ **2.3 GB of 4 GB**. Headroom is fine. Do not raise `num_ctx` past
8192 and do not put embeddings on the GPU.

---

## 1. The central architectural decision

The brief demands two things that pull against each other:

- §3.2: *"Build the agent layer using the Anthropic Claude Agent SDK"*
- §3.2: *"Local LLM — mandatory for the demo — run the submitted demo using Ollama"*

The Claude Agent SDK drives Claude models. It does not drive Ollama. Routing it
through a translation proxy to a 3B local model is fragile, especially for
tool-calling.

**Decision: build an `AgentProvider` interface with two implementations.**

```
AgentProvider (ABC)
├── ClaudeAgentProvider   → Claude Agent SDK (cloud path, needs ANTHROPIC_API_KEY)
└── OllamaAgentProvider   → hand-rolled agent loop against Ollama (demo path, zero keys)
```

Both consume the **same tool registry and the same skill modules**. Only the
loop differs. Selected via `LLM_PROVIDER=ollama|claude` in `.env`, surfaced at
`GET /api/config` and displayed in the UI header.

This satisfies both requirements literally: the Agent SDK *is* the agent layer
for the cloud path, and the demo *does* run on Ollama.

> **This is your demo-video trade-off.** §6 deliverable 8 asks you to "briefly
> cover one important technical trade-off." This is it. Be able to say on camera:
> what the conflict was, what you chose, what you gave up (the local path
> doesn't get Agent SDK hooks/subagents/session-forking), and why that was the
> right call for a 4 GB-VRAM demo box.

**Auth note:** Anthropic's Agent SDK docs state that products built on the SDK
should use API-key authentication, not claude.ai subscription login. So:
- Your **Claude Pro subscription** powers Claude Code — the tool building this.
- The **app's** cloud path documents `ANTHROPIC_API_KEY` as optional, supplied by
  the evaluator. You never need to buy API credit. The demo runs on Ollama.

---

## 2. Repo structure

```
lenny-growth-assistant/
├── docker-compose.yml
├── .env.example
├── .gitignore
├── README.md
├── PRD.md
├── design.md
├── architecture.md
├── agent-transcripts/          # deliverable #6 — includes failures
│   └── README.md
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── alembic/
│   └── app/
│       ├── main.py
│       ├── config.py           # pydantic-settings, all env vars
│       ├── logging.py          # structlog JSON logs
│       ├── db/
│       │   ├── session.py
│       │   └── models.py
│       ├── api/
│       │   ├── health.py
│       │   ├── sessions.py
│       │   ├── messages.py
│       │   ├── artifacts.py
│       │   └── config.py
│       ├── ingest/
│       │   ├── fetch.py        # clone/pull transcript repo
│       │   ├── chunk.py
│       │   ├── embed.py
│       │   └── cli.py          # python -m app.ingest --limit 50
│       ├── retrieval/
│       │   └── search.py       # pgvector kNN + citation assembly
│       ├── agent/
│       │   ├── base.py         # AgentProvider ABC
│       │   ├── claude_sdk.py
│       │   ├── ollama.py
│       │   ├── tools.py        # shared tool registry
│       │   └── router.py
│       ├── skills/
│       │   ├── ship30.py       # encoded writing principles
│       │   └── artifact.py
│       └── errors.py           # structured error envelope
├── frontend/
│   ├── Dockerfile
│   ├── app/
│   ├── components/
│   │   ├── Chat/
│   │   ├── ArtifactViewer/
│   │   ├── CitationChip.tsx
│   │   └── ProviderBadge.tsx
│   └── lib/
└── tests/
    ├── test_health.py
    ├── test_retrieval.py
    ├── test_sessions.py
    ├── test_agent_routing.py
    ├── test_artifacts_security.py
    └── MANUAL_TEST_PLAN.md
```

---

## 3. docker-compose.yml (canonical)

```yaml
services:
  db:
    image: pgvector/pgvector:pg16       # NOT postgres:16 — extension must exist
    environment:
      POSTGRES_USER: lenny
      POSTGRES_PASSWORD: lenny
      POSTGRES_DB: lenny
    ports: ["5432:5432"]
    volumes: ["pgdata:/var/lib/postgresql/data"]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U lenny"]
      interval: 5s
      retries: 10

  api:
    build: ./backend
    env_file: [.env]
    environment:
      DATABASE_URL: postgresql+psycopg://lenny:lenny@db:5432/lenny
      OLLAMA_BASE_URL: http://host.docker.internal:11434
    extra_hosts:
      - "host.docker.internal:host-gateway"   # required on Linux/WSL
    ports: ["8000:8000"]
    volumes:
      - hfcache:/root/.cache/huggingface     # embedding model cache
      - transcripts_cache:/app/data          # cloned transcript repo, re-used across ingest runs
    depends_on:
      db: { condition: service_healthy }

  web:
    build: ./frontend
    environment:
      NEXT_PUBLIC_API_URL: http://localhost:8000
    ports: ["3000:3000"]
    depends_on: [api]

volumes:
  pgdata:
  hfcache:
  transcripts_cache:
```

**Implementation note (Phase 1):** `env_file` uses Compose's `{path, required: false}`
form (Compose v2.24+) so startup works with no `.env` file at all, not just an
empty one — see README for the minimum Compose version. Embeddings are
implemented with `fastembed` (ONNX runtime, CPU-native) rather than
`sentence-transformers`/`torch`, same model, same CPU-only constraint, without
pulling a multi-GB torch/CUDA wheel into the image.

**Host prerequisite that breaks everything if missed:** Ollama binds to
`127.0.0.1` by default and will refuse connections from the container. Set
`OLLAMA_HOST=0.0.0.0` on the host before starting Ollama. Put this in the README
prerequisites section in bold.

**Dev machine is native Windows, not WSL.** `extra_hosts` stays in the compose
file anyway so it also works for a Linux evaluator — it's a no-op on Docker
Desktop for Windows, which resolves `host.docker.internal` natively. On this
machine, `OLLAMA_HOST=0.0.0.0` is set via `setx OLLAMA_HOST 0.0.0.0` (new
terminal required) followed by an Ollama restart — done on the host, not in
this repo. Document this as a Windows-specific bullet in the README
prerequisites.

---

## 4. .env.example

```bash
# ---- Model provider ----
LLM_PROVIDER=ollama              # ollama | claude   (default: ollama, zero keys)

# ---- Local (default demo path, no key required) ----
OLLAMA_BASE_URL=http://host.docker.internal:11434
OLLAMA_MODEL=qwen2.5:3b
OLLAMA_NUM_CTX=8192
OLLAMA_TIMEOUT_S=120

# ---- Cloud (optional) ----
# ANTHROPIC_API_KEY=            # leave blank to run local-only
ANTHROPIC_MODEL=claude-sonnet-5   # verify against Anthropic's models doc at Phase 4 — do not assume

# ---- Retrieval ----
EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
RETRIEVAL_TOP_K=6
RETRIEVAL_SIMILARITY_FLOOR=0.2    # cosine similarity; below this, no-answer path (section 7)
CHUNK_TOKENS=500
CHUNK_OVERLAP=75

# ---- Ingestion ----
TRANSCRIPT_REPO=https://github.com/ChatPRD/lennys-podcast-transcripts
INGEST_EPISODE_LIMIT=25          # --limit 0 = full corpus. Changed from the original 50 after
                                  # Phase 1 measured ~28s/episode CPU embed time — see README
                                  # "Known limitations" for the profiling and PRD.md section 1.2
                                  # for the corrected operational metric.

# ---- Ops ----
LOG_LEVEL=INFO
LOG_FORMAT=json
```

Every variable gets a one-line comment in the README table marked
**required / optional / has-safe-default**.

---

## 5. Database schema

```sql
CREATE EXTENSION IF NOT EXISTS vector;

transcripts (
  id uuid PK, episode_slug text UNIQUE, title text, guest text,
  source_url text, source_path text, content_hash text, ingested_at timestamptz
)

chunks (
  id uuid PK, transcript_id uuid FK, chunk_index int,
  content text, token_count int, embedding vector(384)
)
CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops);

sessions (
  id uuid PK, title text, provider text, model text,
  metadata jsonb, created_at timestamptz, updated_at timestamptz
)

messages (
  id uuid PK, session_id uuid FK, role text CHECK (role IN ('user','assistant','tool')),
  content text, provider text, model text,
  latency_ms int, token_count int, created_at timestamptz
)

citations (
  id uuid PK, message_id uuid FK, chunk_id uuid FK, rank int, score float
)

artifacts (
  id uuid PK, session_id uuid FK, message_id uuid FK,
  type text CHECK (type IN ('markdown','html')),
  title text, content text, created_at timestamptz
)
```

`content_hash` on transcripts gives you the refresh story §3.3 asks for:
re-ingest skips unchanged files, re-embeds changed ones.

---

## 6. API contract

| Method | Path | Notes |
|---|---|---|
| GET | `/health` | Liveness. Always 200 if process is up. |
| GET | `/health/deep` | Per-component status: `db`, `ollama`, `embeddings`, `cloud_llm`. Returns 200 with a status map, never throws. |
| GET | `/api/config` | Active provider, model, and which providers are available. Drives the UI badge. |
| POST | `/api/sessions` | Creates session, returns id. |
| GET | `/api/sessions` | List. |
| GET | `/api/sessions/{id}` | Detail + messages. |
| DELETE | `/api/sessions/{id}` | |
| POST | `/api/sessions/{id}/messages` | The chat call. Returns assistant message + citations + any artifact id. |
| GET | `/api/artifacts/{id}` | Fetch artifact content. |

**Error envelope — use everywhere:**

```json
{ "error": {
    "code": "OLLAMA_UNAVAILABLE",
    "message": "Local model server is not reachable.",
    "detail": "Connection refused to http://host.docker.internal:11434",
    "request_id": "01J..."
}}
```

Codes to define: `OLLAMA_UNAVAILABLE`, `MODEL_TIMEOUT`, `NO_RELEVANT_CONTEXT`,
`EMPTY_CORPUS`, `DB_UNAVAILABLE`, `CLOUD_KEY_MISSING`, `SESSION_NOT_FOUND`,
`VALIDATION_ERROR`.

`EMPTY_CORPUS` is distinct from `NO_RELEVANT_CONTEXT`: the former means
`chunks` has zero rows (ingestion never ran), the latter means retrieval ran
against a real corpus and nothing cleared the similarity floor for this
specific query. Same no-model-call behavior, different message — see section
10's resilience table.

Pydantic models for every request and response body. No bare dicts.

---

## 7. Retrieval and grounding rules

- Chunk on **speaker-turn boundaries** where the transcript format allows,
  falling back to token windows. Never split mid-sentence.
- Every chunk keeps `episode_slug`, `title`, `chunk_index` so a citation can name
  its source.
- `RETRIEVAL_TOP_K=6`. Do **not** raise this for the local model — a 3B model
  degrades sharply with long context.
- **Hard rule in the system prompt:** if retrieval returns nothing above the
  similarity floor, the assistant says it cannot answer from the transcripts. It
  does not answer from general knowledge. Enforce this with a code-level check,
  not only a prompt — if `len(chunks) == 0`, short-circuit and return the
  no-answer response without calling the model.
- Assistant responses carry inline citation markers that map to the `citations`
  rows, rendered as clickable chips in the UI.

---

## 8. Skills

### `skills/ship30.py`

§4.2 says the writing principles must be **encoded in the skill**, not stuffed
into an ad-hoc prompt. So: a module with named, individually-testable
constraints — hook patterns, one-idea-per-section, skimmable formatting rules,
bold-emphasis budget, concrete-takeaway requirement — assembled into the prompt
programmatically.

**Generate in stages.** A 3B model cannot hold a coherent 1,250-word structure in
one shot:

1. `plan_outline(question, chunks)` → 5–7 section headings + the hook angle
2. `expand_section(heading, chunks)` → one section at a time
3. `assemble(sections)` → stitch, dedupe, enforce word-count band, attach citations

At ~40 tok/s on your GPU this lands around 60–90 seconds total. Acceptable for
the demo. Log per-stage latency so you can show it.

### `skills/artifact.py`

Emits `markdown` or `html` artifacts, persists to the `artifacts` table, returns
an id the frontend fetches.

---

## 9. Artifact viewer security

§4.3 explicitly grades whether the evaluator can understand *what the viewer
permits, blocks, and why*. Build it deliberately and document it as a table.

**HTML artifacts:**
```jsx
<iframe
  sandbox="allow-scripts"        // NOTE: no allow-same-origin
  srcDoc={withCSP(artifact.content)}
  referrerPolicy="no-referrer"
/>
```

`allow-scripts` **without** `allow-same-origin` puts the frame in an opaque
origin — scripts run, but cannot touch the parent DOM, cookies, or localStorage.
Adding both together defeats the sandbox entirely. Say this in `design.md`; it is
the single detail that shows you understand the mechanism rather than copying it.

Inject a CSP into the `srcdoc` head:
```
default-src 'none'; style-src 'unsafe-inline'; img-src data:; script-src 'unsafe-inline';
```
This blocks outbound network calls from the artifact — no exfiltration, no remote
script loading.

**Markdown artifacts:** `react-markdown` + `rehype-sanitize`. Do **not** enable
`rehype-raw`. Sanitize server-side too (`nh3`/`bleach`) so the stored content is
clean at rest.

Document a permit/block table in `design.md`:

| Capability | HTML artifact | Markdown artifact |
|---|---|---|
| Inline CSS | allowed | allowed (limited) |
| Inline JS | allowed, sandboxed opaque origin | blocked |
| Network requests | blocked by CSP | blocked |
| Parent DOM / cookies | blocked (no allow-same-origin) | n/a |
| Raw HTML passthrough | n/a | blocked (no rehype-raw) |

---

## 10. Observability and resilience

**Structured logging** via `structlog`, JSON output, every log line carries
`request_id`, `session_id`, `provider`, `model`. Log these events specifically —
they map 1:1 to the failure classes §5 names:

`retrieval.query` (query, k, top_score, latency_ms) ·
`model.call` (provider, model, prompt_tokens, latency_ms) ·
`model.error` (code, provider) · `artifact.render` (type, bytes) ·
`db.error` · `ingest.progress`

**Resilience cases — each needs a test and a graceful UI state:**

| Failure | Behaviour |
|---|---|
| Ollama not running | 503 + `OLLAMA_UNAVAILABLE`, UI shows actionable banner with the `ollama serve` fix |
| `ANTHROPIC_API_KEY` missing | Cloud provider marked unavailable in `/api/config`; UI toggle disabled with tooltip; app still fully works |
| Model timeout | 504 + partial-response note, session preserved |
| Empty retrieval (corpus ingested, no chunk clears the similarity floor for this query) | Honest no-answer, no model call, no hallucination |
| Empty corpus (`chunks` table has zero rows — ingestion never run) | Same no-answer path as empty retrieval, but the message says to run `python -m app.ingest` rather than implying the topic isn't covered. Detected with one cheap `SELECT count(*)` check before the kNN query, not by waiting on a slow query against an empty index. |
| DB down | `/health/deep` reports it; chat returns 503; frontend doesn't white-screen |

---

## 11. Tests — 10 that matter, not 100 that don't

1. `/health/deep` reports per-component status without raising
2. Retrieval returns chunks with resolvable source metadata
3. Empty retrieval returns the no-answer path and makes **zero** model calls
4. Two sessions do not leak context into each other
5. Message + citation persistence round-trips correctly
6. `/api/config` reflects the configured provider and availability
7. Missing `ANTHROPIC_API_KEY` degrades gracefully rather than crashing at boot
8. Ollama unreachable produces the structured `OLLAMA_UNAVAILABLE` envelope
9. Markdown sanitizer strips `<script>` and `on*` handlers
10. HTML artifact iframe props never include `allow-same-origin` (assert on the
    rendered attribute — this is the one that would actually catch a regression)

Plus `tests/MANUAL_TEST_PLAN.md`: a numbered UI checklist — new session, follow-up
question retains context, citation chip opens source, artifact renders beside
chat, provider badge correct, mobile breakpoint, keyboard-only navigation.

---

## 12. Build phases with checkpoints

Do not let Claude Code run ahead. Verify each checkpoint yourself.

| Phase | Work | Checkpoint (you run this) |
|---|---|---|
| 0 · 45 min | Scaffold, compose, health endpoint | `docker compose up` clean; `curl :8000/health` → 200 |
| 1 · 2 h | Ingestion CLI | `python -m app.ingest --limit 50`; `SELECT count(*) FROM chunks` > 2000 |
| 2 · 2 h | Retrieval | CLI query returns 6 chunks with correct episode titles |
| 3 · 3 h | `AgentProvider` + Ollama loop + messages endpoint | `curl` a real question → grounded answer + citations |
| 4 · 2 h | Claude Agent SDK provider + toggle | Toggle flips, `/api/config` reflects it |
| 5 · 4 h | Chat frontend | Multi-turn conversation with citation chips in browser |
| 6 · 3 h | Artifact viewer | HTML artifact renders sandboxed beside chat |
| 7 · 2 h | Ship 30 skill | Produces a 1,150–1,350 word grounded essay |
| 8 · 2 h | Tests + resilience states | All 10 pass; kill Ollama and confirm the banner |
| 9 · 1 h | **Fresh-clone verification** | Clone to a new directory, follow only the README |

Phase 9 is not optional. §7 says they will do exactly this.

---

## 13. Things that will break — pre-empt them

- **`postgres:16` has no pgvector.** Use `pgvector/pgvector:pg16`.
- **Ollama refuses container connections.** `OLLAMA_HOST=0.0.0.0` on the host.
- **The Python Agent SDK spawns the Claude Code CLI**, which needs Node.js. If
  your API container runs the SDK, the image needs Node installed. Confirm this
  at the start of Phase 4 rather than discovering it at hour 40 — I'm confident
  about the dependency but not about the exact version floor, so check the
  quickstart when you get there.
- **`sentence-transformers` downloads the model on first run.** Without the
  `hfcache` volume, every fresh clone re-downloads and an offline evaluator gets
  a hang instead of an app.
- **Next.js hot reload in Docker on Windows/WSL** needs polling
  (`WATCHPACK_POLLING=true`) or it silently stops rebuilding.
- **Don't run embeddings on the GPU.** bge-small on CPU is fast and your 4 GB is
  spoken for.

---

## 14. Deliverable #6 — agent transcripts

Claude Code writes session logs as `.jsonl` under `~/.claude/projects/<slug>/`.
At the end, copy them into `agent-transcripts/`, run a secrets scan, and write a
short `README.md` in that folder listing 3–4 things that went wrong and how you
corrected them.

**Do not sanitise the failures out.** The brief asks for failed attempts
specifically. A transcript folder showing only clean successes reads as edited,
and "did they verify AI work or just paste it?" is the question this whole
assignment exists to answer.
