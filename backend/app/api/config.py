"""GET /api/config — what the UI header badge and provider toggle read.

Reports the *active* provider/model and which providers are *configured*
(available). Availability is a configuration fact (key present, SDK installed),
not a liveness check — `/health/deep` covers liveness.
"""

from __future__ import annotations

import structlog
from fastapi import APIRouter
from pydantic import BaseModel

from app.agent.router import cloud_available, effective_provider
from app.config import settings

log = structlog.get_logger()

router = APIRouter(prefix="/api", tags=["config"])


class ProviderInfo(BaseModel):
    available: bool
    model: str
    detail: str | None = None


class ConfigOut(BaseModel):
    provider: str  # configured provider (LLM_PROVIDER)
    effective_provider: str  # what actually answers (may differ if cloud is configured but unavailable)
    model: str  # model of the effective provider
    fallback_active: bool  # True when claude is configured but unavailable, so ollama serves
    providers: dict[str, ProviderInfo]


@router.get("/config", response_model=ConfigOut)
def get_config() -> ConfigOut:
    cloud_ok, cloud_reason = cloud_available()
    configured = settings.llm_provider
    eff = effective_provider()
    providers = {
        "ollama": ProviderInfo(available=True, model=settings.ollama_model),
        "claude": ProviderInfo(
            available=cloud_ok, model=settings.anthropic_model, detail=cloud_reason
        ),
    }
    return ConfigOut(
        provider=configured,
        effective_provider=eff,
        model=providers[eff].model,
        fallback_active=(configured == "claude" and eff != "claude"),
        providers=providers,
    )
