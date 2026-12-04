"""Exercise the deployment log configuration without live providers."""

import json
import logging
import sys
from pathlib import Path
from typing import Any

import pytest

from evidenceos.infrastructure.safe_logging import SafeDiagnosticFormatter

SECRET = "synthetic-private-token-0123456789"


@pytest.mark.parametrize(
    ("logger_name", "component"),
    [
        ("uvicorn.error", "asgi_server"),
        ("httpx", "http_client"),
        ("httpcore.connection", "http_client"),
        ("sqlalchemy.engine.Engine", "database"),
        ("asyncpg", "database"),
        ("redis.client", "redis"),
        ("evidenceos.worker", "application"),
        ("untrusted." + SECRET, "other"),
    ],
)
def test_diagnostic_drops_all_untrusted_fields(logger_name: str, component: str) -> None:
    try:
        raise RuntimeError("Authorization: Bearer " + SECRET)
    except RuntimeError:
        record = logging.LogRecord(
            logger_name,
            logging.ERROR,
            "/private/" + SECRET,
            42,
            "GET https://provider.invalid/?api_key=%s",
            (SECRET,),
            sys.exc_info(),
            func=SECRET,
            sinfo=SECRET,
        )
    record.exc_text = SECRET
    record.private_context = SECRET
    rendered = SafeDiagnosticFormatter().format(record)
    assert SECRET not in rendered
    assert json.loads(rendered) == {
        "event": "runtime.diagnostic",
        "component": component,
        "level": "error",
    }


def test_formatter_does_not_interpolate_arbitrary_message_objects() -> None:
    class UnsafeMessage:
        def __str__(self) -> str:
            raise AssertionError("Message must never be evaluated")

    record = logging.LogRecord("httpx", logging.WARNING, "", 0, UnsafeMessage(), (), None)
    assert json.loads(SafeDiagnosticFormatter().format(record))["level"] == "warning"


def test_only_static_readiness_event_is_retained() -> None:
    name = "evidenceos.presentation.api.routes.health"
    formatter = SafeDiagnosticFormatter()
    record = logging.LogRecord(name, logging.WARNING, "", 0, "health.database_unavailable", (), None)
    assert json.loads(formatter.format(record))["event"] == "health.database_unavailable"
    record.msg = SECRET
    assert json.loads(formatter.format(record))["event"] == "runtime.diagnostic"


def test_container_logging_config_routes_runtime_diagnostics_to_safe_formatter() -> None:
    root = Path(__file__).resolve().parents[1]
    config: dict[str, Any] = json.loads((root / "logging.json").read_text(encoding="utf-8"))
    assert config["formatters"]["safe"]["()"] == (
        "evidenceos.infrastructure.safe_logging.SafeDiagnosticFormatter"
    )
    assert config["root"]["handlers"] == ["safe"]
    assert config["handlers"]["safe"]["formatter"] == "safe"
    for name in ("uvicorn", "uvicorn.error", "httpx", "httpcore", "sqlalchemy", "asyncpg", "redis"):
        assert config["loggers"][name]["handlers"] == ["safe"]
        assert not config["loggers"][name]["propagate"]
    assert config["loggers"]["uvicorn.access"]["handlers"] == []
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY logging.json ./logging.json" in dockerfile
    assert '"--log-config", "/app/logging.json"' in dockerfile
    assert '"--no-access-log"' in dockerfile
