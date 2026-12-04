"""Deterministic concurrency acceptance without live provider traffic."""

import asyncio

import httpx
import pytest

from evidenceos.domain.errors import AcademicProviderBusy, AcademicProviderError
from evidenceos.infrastructure.config import Settings
from evidenceos.infrastructure.providers.bulkhead import ProviderBulkhead
from evidenceos.infrastructure.providers.circuit_breaker import CircuitBreaker
from evidenceos.presentation.api.app import create_app


async def success() -> int:
    return 42


@pytest.mark.parametrize("limit", [0, -1, 65, True])
def test_invalid_capacity(limit: int) -> None:
    with pytest.raises(ValueError):
        ProviderBulkhead(max_in_flight=limit)


@pytest.mark.asyncio
async def test_saturated_bulkhead_never_starts_rejected_operation() -> None:
    bulkhead = ProviderBulkhead(max_in_flight=1)
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def hold() -> int:
        nonlocal calls
        calls += 1
        entered.set()
        await release.wait()
        return 42

    task = asyncio.create_task(bulkhead.execute(hold))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
        for _ in range(5):
            with pytest.raises(AcademicProviderBusy):
                await bulkhead.execute(hold)
        assert calls == 1
    finally:
        release.set()
        await asyncio.wait_for(task, timeout=2)
    assert await bulkhead.execute(success) == 42


@pytest.mark.asyncio
async def test_release_after_failure_and_cancellation() -> None:
    bulkhead = ProviderBulkhead(max_in_flight=1)

    async def fail() -> int:
        raise AcademicProviderError("fixture failure")

    with pytest.raises(AcademicProviderError):
        await bulkhead.execute(fail)
    entered = asyncio.Event()

    async def hold() -> int:
        entered.set()
        await asyncio.Event().wait()
        return 42

    task = asyncio.create_task(bulkhead.execute(hold))
    try:
        await asyncio.wait_for(entered.wait(), timeout=2)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert await bulkhead.execute(success) == 42


@pytest.mark.asyncio
async def test_api_admission_is_shared_and_isolated_without_tripping_circuit() -> None:
    app = create_app(
        Settings(
            app_env="test",
            database_url="postgresql+asyncpg://u:p@localhost:5432/test",
            openalex_api_key="fixture-key",
        )
    )
    app.state.openalex_bulkhead = ProviderBulkhead(max_in_flight=2)
    app.state.openalex_breaker = CircuitBreaker(failure_threshold=1)
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = {"openalex": 0, "crossref": 0}

    async def upstream(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.openalex.org":
            calls["openalex"] += 1
            if calls["openalex"] == 2:
                entered.set()
            await release.wait()
            return httpx.Response(200, json={"results": []})
        assert request.url.host == "api.crossref.org"
        calls["crossref"] += 1
        return httpx.Response(404)

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as mock,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        app.state.http_client = mock

        async def search() -> httpx.Response:
            return await client.get("/api/v1/academic/works", params={"query": "study"})

        pending = [asyncio.create_task(search()) for _ in range(2)]
        try:
            await asyncio.wait_for(entered.wait(), timeout=2)
            for _ in range(4):
                rejected = await asyncio.wait_for(search(), timeout=2)
                assert rejected.status_code == 503
                assert rejected.headers["Retry-After"] == "1"
                assert rejected.headers["Cache-Control"] == "no-store"
                assert rejected.headers["X-Request-ID"]
                assert "capacity" in rejected.json()["detail"]
            citation = await client.post(
                "/api/v1/academic/citations/verify", json={"doi": "10.1000/example"}
            )
            assert citation.status_code == 200
            assert citation.json()["status"] == "not_found_in_crossref"
            assert calls == {"openalex": 2, "crossref": 1}
        finally:
            release.set()
            results = await asyncio.wait_for(asyncio.gather(*pending), timeout=2)
        assert all(result.status_code == 200 for result in results)
        assert (await search()).status_code == 200
        assert calls == {"openalex": 3, "crossref": 1}
