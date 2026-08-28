"""Structured error envelope — one shape for every error the API returns.

    { "error": { "code", "message", "detail", "request_id" } }

SPEC.md section 6. `request_id` matches the value bound on every structured log
line for the same request, so an error handed to a user is the key to its trace.
"""

from __future__ import annotations

import structlog
from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

log = structlog.get_logger()


class ErrorBody(BaseModel):
    code: str
    message: str
    detail: str | None = None
    request_id: str | None = None


class ErrorEnvelope(BaseModel):
    error: ErrorBody


# code -> (http status, default user-facing message)
ERROR_CATALOG: dict[str, tuple[int, str]] = {
    "VALIDATION_ERROR": (422, "The request body is invalid."),
    "SESSION_NOT_FOUND": (404, "No session with that id."),
    "ARTIFACT_NOT_FOUND": (404, "No artifact with that id."),
    "EMPTY_CORPUS": (409, "The knowledge base is empty — run `python -m app.ingest` first."),
    "NO_RELEVANT_CONTEXT": (200, "The transcripts do not cover this question."),
    "OLLAMA_UNAVAILABLE": (503, "Local model server is not reachable."),
    "MODEL_TIMEOUT": (504, "The model did not respond in time."),
    "CLOUD_KEY_MISSING": (503, "No ANTHROPIC_API_KEY configured for the cloud provider."),
    "CLOUD_UNAVAILABLE": (503, "The cloud model provider is not reachable."),
    "DB_UNAVAILABLE": (503, "The database is not reachable."),
}


class AppError(Exception):
    """Raise anywhere below the API layer; the handler renders the envelope."""

    def __init__(self, code: str, detail: str | None = None, message: str | None = None):
        known = ERROR_CATALOG.get(code)
        self.code = code
        self.status_code = known[0] if known else 500
        self.message = message or (known[1] if known else "Internal error.")
        self.detail = detail
        super().__init__(f"{code}: {detail or self.message}")


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    rid = _request_id(request)
    is_model = any(tok in exc.code for tok in ("MODEL", "OLLAMA", "CLOUD"))
    log.info("model.error" if is_model else "api.error", code=exc.code, detail=exc.detail)
    body = ErrorEnvelope(
        error=ErrorBody(code=exc.code, message=exc.message, detail=exc.detail, request_id=rid)
    )
    return JSONResponse(status_code=exc.status_code, content=body.model_dump())


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    rid = _request_id(request)
    log.error("api.error", code="INTERNAL", detail=str(exc), exc_info=exc)
    body = ErrorEnvelope(
        error=ErrorBody(code="INTERNAL", message="Internal error.", detail=None, request_id=rid)
    )
    return JSONResponse(status_code=500, content=body.model_dump())
