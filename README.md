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
docker compose exec api python -m app.ingest --limit 50
```

`--limit` defaults to `INGEST_EPISODE_LIMIT` (50). Re-running skips episodes
whose `content_hash` hasn't changed. First run downloads the embedding model
into the `hfcache` volume — subsequent runs and restarts reuse it.

## Status

Phase 0 (scaffold, compose, health endpoint) and Phase 1 (ingestion CLI)
complete. See `SPEC.md` section 12 for the remaining build phases.
