from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import artifacts, config, health, messages, sessions
from app.config import settings
from app.errors import (
    AppError,
    ErrorBody,
    ErrorEnvelope,
    app_error_handler,
    unhandled_error_handler,
)
from app.logging import configure_logging

configure_logging()
log = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Bring the schema to head on startup so a fresh clone (`docker compose up`
    # before any ingest) answers the first chat request with the honest
    # EMPTY_CORPUS path, not a missing-table 500. Failure here is non-fatal: the
    # API still starts and /health/deep reports the DB state — degraded, not dead.
    try:
        from app.db.migrate import run_migrations

        run_migrations()
        log.info("startup.migrations", status="ok")
    except Exception as exc:  # noqa: BLE001
        log.error("startup.migrations", status="error", detail=str(exc)[:300])
    yield


app = FastAPI(title="Lenny Growth Assistant API", lifespan=lifespan)

# The chat UI (Phase 5) is a separate origin (Next.js dev server on :3000) that
# calls this API directly from the browser. Without CORS every fetch is blocked.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["x-request-id"],
)

app.include_router(health.router)
app.include_router(config.router)
app.include_router(sessions.router)
app.include_router(messages.router)
app.include_router(artifacts.router)

app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(Exception, unhandled_error_handler)


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    body = ErrorEnvelope(
        error=ErrorBody(
            code="VALIDATION_ERROR",
            message="The request body is invalid.",
            detail="; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()),
            request_id=getattr(request.state, "request_id", None),
        )
    )
    return JSONResponse(status_code=422, content=body.model_dump())


@app.middleware("http")
async def request_context(request: Request, call_next):
    rid = request.headers.get("x-request-id") or uuid.uuid4().hex
    request.state.request_id = rid
    structlog.contextvars.bind_contextvars(request_id=rid, path=request.url.path)
    try:
        response = await call_next(request)
    finally:
        structlog.contextvars.clear_contextvars()
    response.headers["x-request-id"] = rid
    return response
