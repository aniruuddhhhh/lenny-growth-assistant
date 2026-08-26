# Project rules — read before every task

Build spec: SPEC.md. Scope decisions: PRD.md section 1.4.

## Non-negotiable constraints
- Hardware: 16GB RAM, GTX 1650 with **4GB VRAM**. Local model is `qwen2.5:3b`. Never suggest 7B+ models.
- Ollama runs on the HOST, not in Docker. Reach it via `host.docker.internal`.
- Postgres image is `pgvector/pgvector:pg16`. NEVER `postgres:16`.
- Embeddings run on **CPU** (bge-small-en-v1.5). Never on GPU.
- `docker compose up` with an EMPTY `.env` must fully work. No API key may be required to start.
- Two agent providers behind one `AgentProvider` interface: Claude Agent SDK (cloud) and a hand-rolled Ollama loop (local). Do NOT route the Agent SDK at Ollama.
- Dev machine is native Windows, not WSL. Keep `extra_hosts: host.docker.internal:host-gateway` in `docker-compose.yml` regardless (harmless on Windows, needed for a Linux evaluator). `OLLAMA_HOST=0.0.0.0` is set on this host via `setx OLLAMA_HOST 0.0.0.0` + an Ollama restart — done manually, not in this repo. Document as a Windows-specific step in README prerequisites.
- `OLLAMA_MODEL` is the only model-selection knob. No auto-fallback logic to `llama3.2:3b` — document the fallback model in the README as a manual swap, do not build switching code for it.

## Out of scope — do not build
Auth, multi-tenancy, streaming, reranking, artifact editing, cloud deployment.
See PRD.md section 1.4. If you think one is needed, ask me first.

## Working rules
- Build ONE phase at a time. Stop at each checkpoint in SPEC.md section 12 and wait.
- Never write secrets to any file. `.env` is gitignored.
- Prefer editing existing files over creating new ones.
