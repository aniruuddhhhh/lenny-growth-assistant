# Lenny Growth Assistant

Grounded conversational assistant over Lenny's Podcast transcripts. See
`PRD.md` for the product brief and `SPEC.md` for the full build spec.

## Prerequisites

1. **Docker Desktop with Docker Compose v2.24.0 or newer.** `docker-compose.yml`
   uses the `env_file: [{path, required: false}]` form so startup works with no
   `.env` file at all; older Compose versions don't parse that form and fail
   with a config error. Check with `docker compose version`.

2. **[Ollama](https://ollama.com) installed on the host** (not in Docker), with
   the demo model pulled:

   ```bash
   ollama pull qwen2.5:3b
   ```

3. **Make Ollama listen on all interfaces.** Ollama binds to `127.0.0.1` by
   default and will refuse connections from the API container. Set `OLLAMA_HOST`
   to `0.0.0.0` on the host and restart Ollama:

   - **Windows:**
     ```powershell
     setx OLLAMA_HOST 0.0.0.0
     ```
     Then quit Ollama from the system tray and relaunch it (a `setx` change is
     not picked up by an already-running process, and not by the terminal that
     ran it — open a new one).

   - **macOS / Linux:** run the server with the variable set —
     ```bash
     OLLAMA_HOST=0.0.0.0 ollama serve
     ```
     or set it persistently (`launchctl setenv` / a systemd override) and
     restart the service.

   **Verify Ollama is running** (from the host):

   ```bash
   curl http://localhost:11434/api/tags
   ```

   A JSON list including `qwen2.5:3b` means the server is up. Whether the
   container can actually *reach* it (i.e. `OLLAMA_HOST` took effect) is
   confirmed after startup by `curl http://localhost:8000/health/deep` — the
   `ollama` component there reports `ok` only if the API container connected
   successfully.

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

The API runs the Alembic migrations on startup, so the schema exists as soon as
`docker compose up` is healthy — a chat request before any ingest returns a
clean `EMPTY_CORPUS` ("run the ingest command"), not an error. This command
(re-)runs the migrations too, then clones/pulls the transcript repo and embeds
it (CPU-only, `fastembed`, `BAAI/bge-small-en-v1.5`):

```bash
docker compose exec api python -m app.ingest --limit 25
```

`--limit` defaults to `INGEST_EPISODE_LIMIT` (**25**). Pass `--limit 0` to
ingest the full corpus (~303 episodes) — see "Known limitations" below for
how long that actually takes. Re-running skips episodes whose `content_hash`
hasn't changed. First run downloads the embedding model into the `hfcache`
volume — subsequent runs and restarts reuse it.

**Capped-corpus selection is stride-sampled (scope decision, not a default).**
`--limit N` takes every ⌊total/N⌋th episode from the alphabetically sorted list,
not the first `N`. Taking the first `N` confined the demo corpus to slugs A–C,
so questions about any later-alphabet guest returned a correct-but-useless
"not covered" decline. Striding spans A–Z on the same budget and stays fully
deterministic. `--limit 0` ingests everything and is unaffected. See
`architecture.md` §4.

Ingestion only upserts the episodes in the current selection — it never deletes
transcripts that were ingested by a previous run with different parameters. To
re-ingest from a clean slate (e.g. after changing `--limit` or the selection
logic), drop the database volume first:

```bash
docker compose down -v && docker compose up -d
docker compose exec api python -m app.ingest --limit 25
```

## Trying it

Run these from the **host** — the API port (`8000`) is published, and `curl` is
not installed inside the container image, so `docker compose exec api curl ...`
would fail. The interactive API docs are at http://localhost:8000/docs.

```bash
# component health (db, ollama, embeddings, cloud provider)
curl http://localhost:8000/health/deep

# which provider is active and which are available
curl http://localhost:8000/api/config

# start a session, then ask a grounded question
SID=$(curl -s -X POST http://localhost:8000/api/sessions \
  -H 'content-type: application/json' -d '{}' | python -c 'import sys,json;print(json.load(sys.stdin)["id"])')

curl -s -X POST http://localhost:8000/api/sessions/$SID/messages \
  -H 'content-type: application/json' \
  -d '{"content":"How did Snyk approach product-led growth?"}'
```

The response carries the assistant message, its citations (each resolving to a
specific episode), and a `grounded` flag.

## Using the chat UI

Open http://localhost:3000. Start a new chat from the rail, ask a question, and
the answer renders with its sources grouped by episode — **Sources cited** when
the model emitted inline `[n]` markers, **Sources consulted** when it did not
(the common case for the local 3B model). Expand a group to read the exact
passages. The provider badge at the bottom of the rail shows which model is
answering and its health.

The UI is a separate origin (the Next.js dev server on `:3000`) that calls the
API directly from the browser, so the API allows that origin via CORS.
`CORS_ALLOW_ORIGINS` (comma-separated, default
`http://localhost:3000,http://127.0.0.1:3000`) controls this — change it only if
you serve the frontend from a different host or port.

If Ollama isn't reachable or the corpus is empty, the UI says so in place and
names the command to fix it rather than showing a generic error.

### Ship 30 essays

Ask for an essay ("write me a Ship 30 essay about user onboarding and
activation") and the assistant runs a staged generation — outline, then
section-by-section expansion, then assembly — and delivers the result as a
**markdown artifact** you open beside the chat. It is grounded in the same
retrieved passages as a normal answer, enforced to 1,150–1,350 words, and
carries a Sources list. On the local 3B model this takes roughly 1.5–4 minutes;
the loading indicator escalates its message past ~45s to say so. If the corpus
covers the topic too thinly (fewer than four passages above the similarity
floor), the assistant declines rather than pad a thin essay. The writing
principles are encoded as a module (`backend/app/skills/ship30_principles.py`),
swappable in one file.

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

Phases 0–7 and 9 complete:

- **0** scaffold + compose + health
- **1** ingestion CLI (fetch, chunk, CPU embed, incremental upsert)
- **2** pgvector retrieval + citation assembly with content dedup
- **3** `AgentProvider` interface, local Ollama loop, shared tool registry, chat/session endpoints
- **4** `ClaudeAgentProvider` cloud path via the Claude Agent SDK, `LLM_PROVIDER` toggle at `/api/config`
- **5** chat frontend — multi-turn, citations grouped by episode with the cited/consulted distinction, session rail, provider badge, honest-decline / empty-corpus / Ollama-unavailable / timeout states
- **6** artifact viewer — `artifacts` table → `GET /api/artifacts/{id}`, rendered beside the conversation in a sandboxed iframe (`allow-scripts`, no `allow-same-origin`) with an injected CSP blocking network egress; markdown sanitised server-side at rest and again on render
- **7** Ship 30 essay skill — staged generation, principles encoded as a module, deterministic markdown artifact, k=10 retrieval with the same similarity floor and a thin-coverage decline
- **9** documentation reconciled against the shipped code; this README verified for a cold clone-and-run

**Phase 8 (automated tests) was cut for time.** There are no `pytest` cases. What
was verified, and how, is in `tests/MANUAL_TEST_PLAN.md` — manual `curl` / SQL
checks during the build plus a by-hand UI checklist. This is stated plainly
rather than implied: the ten SPEC.md §11 tests are not present.

`docker compose up` with no `.env` runs the full local path with no keys; a real
question returns a grounded answer with citations persisted to the database.
