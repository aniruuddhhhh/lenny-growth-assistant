"""structlog configuration — JSON lines, one config call at process start.

Every log line in the request path carries `request_id`, and where available
`session_id`, `provider`, `model` (SPEC.md section 10). Bind them once per
request with `structlog.contextvars.bind_contextvars` and they ride along on
every downstream `log.info(...)` without being repeated at each call site.
"""

import logging
import sys

import structlog

from app.config import settings


def configure_logging() -> None:
    shared_processors = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    if settings.log_format == "json":
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer()

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping().get(settings.log_level.upper(), logging.INFO)
        ),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )
