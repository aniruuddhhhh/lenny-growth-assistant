from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ---- Model provider ----
    llm_provider: str = "ollama"  # ollama | claude

    # ---- Local (default demo path, no key required) ----
    ollama_base_url: str = "http://host.docker.internal:11434"
    ollama_model: str = "qwen2.5:3b"
    ollama_num_ctx: int = 8192
    ollama_timeout_s: int = 120

    # ---- Cloud (optional) ----
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-sonnet-5"
    cloud_timeout_s: int = 120

    # ---- Database ----
    database_url: str = "postgresql+psycopg://lenny:lenny@db:5432/lenny"

    # ---- Retrieval ----
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    retrieval_top_k: int = 6
    # cosine similarity; below this → NO_RELEVANT_CONTEXT, no model call (SPEC.md §7).
    # Calibrated 2026-08-27 with the BGE query prefix in place: off-topic ceiling
    # 0.67, on-topic floor 0.71 — a ~0.04 margin. See README "Known limitations".
    retrieval_similarity_floor: float = 0.70
    chunk_tokens: int = 500
    chunk_overlap: int = 75

    # ---- Ingestion ----
    transcript_repo: str = "https://github.com/ChatPRD/lennys-podcast-transcripts"
    ingest_episode_limit: int = 25  # 0 = full corpus via `--limit 0`; see README "Known limitations"

    # ---- Ops ----
    log_level: str = "INFO"
    log_format: str = "json"

    # ---- Frontend ----
    # Browser origins allowed to call the API directly (the Next.js dev server).
    # Comma-separated. The chat UI (Phase 5) runs at :3000 and calls :8000.
    cors_allow_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allow_origins.split(",") if o.strip()]


settings = Settings()
