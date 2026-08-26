# Lenny Growth Assistant

Grounded conversational assistant over Lenny's Podcast transcripts. See
`PRD.md` for the product brief and `SPEC.md` for the full build spec.

## Prerequisites

- Docker Desktop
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

Works with an empty `.env` — no API key is required to start. Copy
`.env.example` to `.env` only if you want to change defaults or add
`ANTHROPIC_API_KEY` for the optional cloud path.

- API: http://localhost:8000 (`/health`)
- Web: http://localhost:3000

## Status

Phase 0 (scaffold, compose, health endpoint) complete. See `SPEC.md` section
12 for the remaining build phases.
