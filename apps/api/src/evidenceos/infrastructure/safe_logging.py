"""Safe runtime diagnostics: allowlist fields, not secret-pattern guesses.

Do not call LogRecord.getMessage or formatException: dependency arguments,
exception values, stack traces and logger names may contain private data.
"""

import json
import logging

_COMPONENTS = (
    ("uvicorn", "asgi_server"),
    ("httpx", "http_client"),
    ("httpcore", "http_client"),
    ("sqlalchemy", "database"),
    ("asyncpg", "database"),
    ("redis", "redis"),
    ("evidenceos", "application"),
)
_LEVELS = {
    logging.DEBUG: "debug",
    logging.INFO: "info",
    logging.WARNING: "warning",
    logging.ERROR: "error",
    logging.CRITICAL: "critical",
}


class SafeDiagnosticFormatter(logging.Formatter):
    """Emit a minimal, fixed-schema diagnostic, never arbitrary log text."""

    def format(self, record: logging.LogRecord) -> str:
        component = "other"
        for prefix, group in _COMPONENTS:
            if record.name == prefix or record.name.startswith(prefix + "."):
                component = group
                break
        # Match only static messages without arguments or exception context.
        event = "runtime.diagnostic"
        if (
            component == "application"
            and record.name == "evidenceos.presentation.api.routes.health"
            and record.msg == "health.database_unavailable"
            and not record.args
            and not record.exc_info
            and not record.stack_info
        ):
            event = "health.database_unavailable"
        return json.dumps(
            {
                "event": event,
                "component": component,
                "level": _LEVELS.get(record.levelno, "other"),
            },
            separators=(",", ":"),
            ensure_ascii=True,
        )
