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

    # ---- Database ----
    database_url: str = "postgresql+psycopg://lenny:lenny@db:5432/lenny"

    # ---- Retrieval ----
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    retrieval_top_k: int = 6
    retrieval_similarity_floor: float = 0.2  # cosine similarity; below this, treat as no match (SPEC.md §7)
    chunk_tokens: int = 500
    chunk_overlap: int = 75

    # ---- Ingestion ----
    transcript_repo: str = "https://github.com/ChatPRD/lennys-podcast-transcripts"
    ingest_episode_limit: int = 25  # 0 = full corpus via `--limit 0`; see README "Known limitations"

    # ---- Ops ----
    log_level: str = "INFO"
    log_format: str = "json"


settings = Settings()
