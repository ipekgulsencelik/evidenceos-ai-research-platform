"""Exercise the deployment log configuration without live providers."""

import json
import logging
import subprocess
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
    record.__dict__["private_context"] = SECRET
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
    record = logging.LogRecord(
        name, logging.WARNING, "", 0, "health.database_unavailable", (), None
    )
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
    assert config["loggers"]["uvicorn.access"]["handlers"] == ["discard"]
    assert config["handlers"]["discard"]["class"] == "logging.NullHandler"
    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY logging.json ./logging.json" in dockerfile
    assert '"--log-config", "/app/logging.json"' in dockerfile
    # Uvicorn's --no-access-log clears handlers after dictConfig, enabling lastResort.
    assert '"--no-access-log"' not in dockerfile


def test_actual_logging_config_in_isolated_process() -> None:
    root = Path(__file__).resolve().parents[1]
    script = """
import logging
import sys

import uvicorn

# Exercise Uvicorn's real configuration order, not only dictConfig.
uvicorn.Config("unused:app", log_config=sys.argv[1])
secret = "synthetic-private-token-0123456789"
logging.getLogger("httpx").info("GET https://example.invalid/?key=%s", secret)
logging.getLogger("uvicorn.access").critical("GET /private/%s", secret)
logging.getLogger("sqlalchemy.engine.Engine").warning("SQL parameter %s", secret)
try:
    raise RuntimeError(secret)
except RuntimeError:
    logging.getLogger("uvicorn.error").exception("ASGI exception: %s", secret)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(root / "logging.json")],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    assert SECRET not in result.stdout + result.stderr
    assert result.stdout == ""
    assert [json.loads(line) for line in result.stderr.splitlines()] == [
        {"event": "runtime.diagnostic", "component": "database", "level": "warning"},
        {"event": "runtime.diagnostic", "component": "asgi_server", "level": "error"},
    ]
