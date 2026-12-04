"""Deterministic circuit tests; no sleeps for cooldown or live provider calls."""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from evidenceos.domain.errors import (
    AcademicConfigurationError,
    AcademicProviderCircuitOpen,
    AcademicProviderError,
)
from evidenceos.infrastructure.config import Settings
from evidenceos.infrastructure.providers.circuit_breaker import CircuitBreaker
from evidenceos.presentation.api.app import create_app


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


async def fail() -> int:
    raise AcademicProviderError("upstream failure")


async def success() -> int:
    return 42


@pytest.mark.asyncio
async def test_consecutive_failure_threshold_and_recovery() -> None:
    clock = Clock()
    breaker = CircuitBreaker(failure_threshold=2, cooldown_seconds=10, clock=clock)
    with pytest.raises(AcademicProviderError):
        await breaker.execute(fail)
    assert await breaker.execute(success) == 42
    for _ in range(2):
        with pytest.raises(AcademicProviderError):
            await breaker.execute(fail)
    with pytest.raises(AcademicProviderCircuitOpen) as caught:
        await breaker.execute(success)
    assert caught.value.retry_after_seconds == 10
    clock.now = 9.2
    with pytest.raises(AcademicProviderCircuitOpen) as caught:
        await breaker.execute(success)
    assert caught.value.retry_after_seconds == 1
    clock.now = 10
    assert await breaker.execute(success) == 42
    assert await breaker.execute(success) == 42


@pytest.mark.asyncio
async def test_single_probe_and_cancellation_reopen() -> None:
    clock = Clock()
    breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=10, clock=clock)
    with pytest.raises(AcademicProviderError):
        await breaker.execute(fail)
    clock.now = 10
    entered = asyncio.Event()
    release = asyncio.Event()

    async def probe() -> int:
        entered.set()
        await release.wait()
        return 42

    task = asyncio.create_task(breaker.execute(probe))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        with pytest.raises(AcademicProviderCircuitOpen):
            await breaker.execute(success)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    with pytest.raises(AcademicProviderCircuitOpen) as caught:
        await breaker.execute(success)
    assert caught.value.retry_after_seconds == 10
    clock.now = 20
    assert await breaker.execute(success) == 42


@pytest.mark.asyncio
async def test_stale_completion_cannot_reset_newer_state() -> None:
    clock = Clock()
    breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=10, clock=clock)
    entered = asyncio.Event()
    release = asyncio.Event()

    async def old_request() -> int:
        entered.set()
        await release.wait()
        return 42

    task = asyncio.create_task(breaker.execute(old_request))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        with pytest.raises(AcademicProviderError):
            await breaker.execute(fail)
        release.set()
        assert await asyncio.wait_for(task, timeout=2) == 42
        with pytest.raises(AcademicProviderCircuitOpen):
            await breaker.execute(success)
    finally:
        release.set()
        await task


@pytest.mark.asyncio
async def test_failed_probe_restarts_full_cooldown() -> None:
    clock = Clock()
    breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=10, clock=clock)
    with pytest.raises(AcademicProviderError):
        await breaker.execute(fail)
    clock.now = 10
    with pytest.raises(AcademicProviderError):
        await breaker.execute(fail)
    with pytest.raises(AcademicProviderCircuitOpen) as caught:
        await breaker.execute(success)
    assert caught.value.retry_after_seconds == 10


@pytest.mark.asyncio
async def test_configuration_errors_do_not_trip_closed_circuit() -> None:
    breaker = CircuitBreaker(failure_threshold=1)

    async def missing_key() -> int:
        raise AcademicConfigurationError("missing fixture key")

    with pytest.raises(AcademicConfigurationError):
        await breaker.execute(missing_key)
    assert await breaker.execute(success) == 42


def test_independent_provider_circuits_and_api_retry_hint() -> None:
    app = create_app(
        Settings(
            app_env="test",
            database_url="postgresql+asyncpg://u:p@localhost:5432/test",
            openalex_api_key="fixture-key",
        )
    )
    calls = {"openalex": 0, "crossref": 0}

    def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.openalex.org":
            calls["openalex"] += 1
            return httpx.Response(503)
        assert request.url.host == "api.crossref.org"
        calls["crossref"] += 1
        return httpx.Response(404)

    with TestClient(app) as client:
        # The async client is used only on the TestClient's own event loop.
        original = app.state.http_client
        mock = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        app.state.http_client = mock

        @app.on_event("shutdown")
        async def close_mock() -> None:
            await mock.aclose()

        try:
            for _ in range(3):
                assert client.get("/api/v1/academic/works", params={"query": "study"}).status_code == 502
            blocked = client.get("/api/v1/academic/works", params={"query": "study"})
            assert blocked.status_code == 503
            assert 1 <= int(blocked.headers["Retry-After"]) <= 30
            assert blocked.headers["Cache-Control"] == "no-store"
            assert blocked.headers["X-Request-ID"]
            for _ in range(4):
                result = client.post(
                    "/api/v1/academic/citations/verify", json={"doi": "10.1000/example"}
                )
                assert result.status_code == 200
                assert result.json()["status"] == "not_found_in_crossref"
            assert calls == {"openalex": 3, "crossref": 4}
        finally:
            app.state.http_client = original
