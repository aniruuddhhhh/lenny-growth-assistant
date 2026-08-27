"""Liveness and deep health (SPEC.md section 6).

`/health` must never touch the DB — a slow query must not get a live container
restarted. `/health/deep` checks every component and always returns 200 with a
status map; it never raises.
"""

from __future__ import annotations

import httpx
import structlog
from fastapi import APIRouter
from sqlalchemy import text

from app.agent.router import cloud_available
from app.config import settings
from app.db.session import SessionLocal

log = structlog.get_logger()

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _check_db() -> dict:
    try:
        db = SessionLocal()
        try:
            db.execute(text("SELECT 1"))
            n = db.execute(text("SELECT count(*) FROM chunks")).scalar_one()
        finally:
            db.close()
        return {"status": "ok", "chunks": int(n)}
    except Exception as exc:  # noqa: BLE001 - deep health must never raise
        return {"status": "error", "detail": str(exc)[:200]}


def _check_ollama() -> dict:
    if settings.llm_provider != "ollama":
        return {"status": "skipped", "detail": "LLM_PROVIDER is not 'ollama'"}
    try:
        r = httpx.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags", timeout=3)
        r.raise_for_status()
        models = [m.get("name") for m in r.json().get("models", [])]
        ready = settings.ollama_model in models
        return {
            "status": "ok" if ready else "degraded",
            "models": models,
            "detail": None if ready else f"configured model '{settings.ollama_model}' not pulled",
        }
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "detail": f"{type(exc).__name__}: {str(exc)[:150]}"}


def _check_embeddings() -> dict:
    try:
        from app.ingest.embed import EMBED_CACHE_DIR, embed_query

        vec = embed_query("healthcheck", settings.embedding_model, EMBED_CACHE_DIR)
        return {"status": "ok", "dim": len(vec)}
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "detail": f"{type(exc).__name__}: {str(exc)[:150]}"}


@router.get("/health/deep")
def health_deep() -> dict:
    cloud_ok, cloud_reason = cloud_available()
    components = {
        "db": _check_db(),
        "ollama": _check_ollama(),
        "embeddings": _check_embeddings(),
        "cloud_llm": {"status": "available" if cloud_ok else "unavailable", "detail": cloud_reason},
    }
    healthy = {"ok", "skipped", "available", "unavailable"}
    overall = "ok" if all(c["status"] in healthy for c in components.values()) else "degraded"
    return {"status": overall, "components": components}
