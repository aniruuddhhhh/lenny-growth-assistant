# Lenny Growth Assistant

Grounded conversational assistant over Lenny's Podcast transcripts. See
`PRD.md` for the product brief and `SPEC.md` for the full build spec.

## Prerequisites

- Docker Desktop with **Docker Compose v2.24.0 or newer**. `docker-compose.yml`
  uses the `env_file: [{path, required: false}]` form so startup works with no
  `.env` file at all; older Compose versions don't parse that form and fail
  with a config error. Verified against Compose v5.1.4 (`docker compose
  version`).
- [Ollama](https://ollama.com) installed on the **host** (not in Docker), with
  the local model pulled: `ollama pull qwen2.5:3b`

**Ollama must accept connections from the container.** By default it only
binds to `127.0.0.1` and will refuse the API container's requests.

- **Windows (this project's dev machine):** set the host environment variable
  and restart Ollama:

  ```powershell
  setx OLLAMA_HOST 0.0.0.0
  ```

  Open a **new** terminal (`setx` doesn't affect the current one), then
  restart Ollama so it picks up the variable.

- **macOS/Linux:** `OLLAMA_HOST=0.0.0.0 ollama serve`

## Running

```bash
docker compose up
```

`.env` is **optional** — with no `.env` file present at all (not just an empty
one), the app starts on defaults: local Ollama provider, no cloud key. Copy
`.env.example` to `.env` only if you want to change a default or add
`ANTHROPIC_API_KEY` for the optional cloud path.

Two variables are fixed in `docker-compose.yml` and **cannot** be overridden
by `.env`: `DATABASE_URL` (points `api` at the `db` service) and
`OLLAMA_BASE_URL` (points `api` at the host via `host.docker.internal`).
Compose's `environment:` block always wins over `env_file:` for the same key,
so setting either in `.env` has no effect — this is intentional, not a bug.

- API: http://localhost:8000 (`/health`)
- Web: http://localhost:3000

## Ingesting transcripts

Runs migrations automatically, then clones/pulls the transcript repo and
embeds it (CPU-only, `fastembed`, `BAAI/bge-small-en-v1.5`):

```bash
docker compose exec api python -m app.ingest --limit 25
```

`--limit` defaults to `INGEST_EPISODE_LIMIT` (**25**). Pass `--limit 0` to
ingest the full corpus (~303 episodes) — see "Known limitations" below for
how long that actually takes. Re-running skips episodes whose `content_hash`
hasn't changed. First run downloads the embedding model into the `hfcache`
volume — subsequent runs and restarts reuse it.

## Known limitations

**Ingestion throughput is CPU-embedding-bound, not I/O- or DB-bound.**
Measured on the documented dev machine (12 logical cores visible to the
container): embedding a batch of 47 real transcript chunks (mean 413 tokens,
chunk budget 500) took **~33s** — essentially the sum of each chunk's solo
cost (a single ~488-token chunk alone took 0.77s; 47 of them took 32.75s,
i.e. batching produced no measurable speedup at this chunk length). The
50-episode Phase 1 ingest run averaged **~28s/episode** end to end
(23m9s / 50 episodes), of which chunking and DB writes were negligible
(under 1s/episode combined) — the entire cost sits in the embedding call
itself.

Two specific things were ruled out during Phase 1's investigation:
- **Not a per-chunk-call or per-chunk-commit bug.** `embed_texts()` already
  batches the full episode's chunk list into one `model.embed()` call, and
  `db.commit()` already runs once per episode, not once per chunk.
- **Not thread starvation.** `nproc`/`os.cpu_count()` both report 12 inside
  the container, and explicitly pinning ONNX Runtime's thread count (6 vs 12
  vs default-auto) made no measurable difference (31–36s across all three).

**Unconfirmed hypothesis:** the model fastembed loads for
`BAAI/bge-small-en-v1.5` is the int8-quantized `qdrant/bge-small-en-v1.5-onnx-q`
variant — the only variant registered under that name in fastembed's model
list, so there's no fp32 build to A/B against directly. Quantized int8 ONNX
kernels get their speed advantage from VNNI CPU instructions; if those
aren't reliably exposed through Docker Desktop's virtualization layer, ONNX
Runtime can fall back to a slower emulated int8 path, which would make the
"optimized" quantized model slower than plain fp32 here. This has **not**
been confirmed — there was no way to test fp32 bge-small directly through
fastembed's registry — and should be treated as an open question, not a
diagnosis, if picked back up later.

**Practical consequence:** `INGEST_EPISODE_LIMIT` defaults to 25 (not 50) so
a fresh-clone ingest stays close to the PRD's 15-minute operational budget
(see `PRD.md` section 1.2). A full-corpus ingest (`--limit 0`) is a separate,
unbounded one-time operation — extrapolating the measured ~28s/episode rate
across all ~303 episodes puts it at roughly **2–2.5 hours**, not something to
run inline before a demo.

**The retrieval similarity floor has a thin calibration margin.**
`RETRIEVAL_SIMILARITY_FLOOR` defaults to **0.70**. It was calibrated (2026-08-27)
by measuring top-1 cosine similarity across five queries in each of three
classes, with the BGE query-instruction prefix applied to queries:

| Class | Top-1 range | Example |
|---|---|---|
| On-topic (covered) | 0.71 – 0.74 | "How should I approach a pricing change for our B2B SaaS product" |
| Adjacent, uncovered | 0.63 – 0.73 | "What accounting software should a small nonprofit use" |
| Off-topic | 0.54 – 0.67 | "How does compound interest work on a savings account" |

The on-topic floor (0.71) sits only ~0.04 above the off-topic ceiling (0.67),
and the adjacent-uncovered class straddles the line. A single global cosine
threshold cannot cleanly separate these classes — full-sentence queries all
regress toward the corpus centroid because the corpus is one genre (people
talking conversationally about product and growth). 0.70 was chosen to keep
**false passes near zero** (a fabricated-looking grounded answer is worse than
a decline), at the cost of occasionally declining a genuinely-covered question
that was phrased tersely or obliquely.

**Workaround when the assistant wrongly declines:** rephrase the question more
specifically — name the domain, the company stage, the metric. "pricing" alone
may fall below the floor; "how to run a B2B SaaS pricing change" clears it.

An earlier calibration (floor 0.60) was invalidated: its off-topic probes were
short keyword fragments, which embed very differently from the natural-language
questions users actually type. The BGE query prefix (see `architecture.md` §5)
was added during this pass; it barely moved the bands, confirming fastembed's
note that v1.5 has low prefix dependence. Settling this properly needs a
labelled evaluation set, which this engagement did not have.

## Status

Phases 0–3 complete: scaffold + compose + health (0), ingestion CLI (1),
pgvector retrieval + citation assembly (2), and the `AgentProvider` interface
with the local Ollama loop, shared tool registry, and the chat/session
endpoints (3). A real question now returns a grounded answer with citations
persisted to the database. See `SPEC.md` section 12 for the remaining phases
(Claude Agent SDK provider, frontend, artifact viewer, Ship 30 skill).
