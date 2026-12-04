"""Repeated bounded saturation, outage and recovery cycles; synthetic traffic only."""

import asyncio
import gc
import json
import os
import tracemalloc
from collections import Counter
from time import perf_counter

import httpx
import pytest

from evidenceos.infrastructure.config import Settings
from evidenceos.infrastructure.providers.circuit_breaker import CircuitBreaker
from evidenceos.presentation.api.app import create_app


def allocation_bucket(filename: str) -> str:
    """Classify allocator locations without exposing paths or source text."""
    normalized = "/" + filename.replace("\\", "/").strip("/")
    for package in (
        "evidenceos",
        "_pytest",
        "pytest_asyncio",
        "httpx",
        "httpcore",
        "fastapi",
        "starlette",
        "anyio",
        "pydantic",
        "logging",
        "asyncio",
        "tracemalloc",
    ):
        if f"/{package}/" in normalized or normalized.endswith(f"/{package}.py"):
            return package
    if normalized.endswith("/test_academic_resilience_cycles.py"):
        return "benchmark"
    return "other"


def test_allocation_bucket_uses_fixed_labels() -> None:
    assert allocation_bucket("/private/path/site-packages/_pytest/logging.py") == "_pytest"
    assert allocation_bucket("C:\\private\\src\\evidenceos\\module.py") == "evidenceos"
    assert allocation_bucket("/private/unknown.py") == "other"


@pytest.mark.asyncio
@pytest.mark.parametrize("cycles", [20, 200])
async def test_repeated_resilience_cycles(cycles: int) -> None:
    if cycles == 200 and os.environ.get("EVIDENCEOS_RUN_EXTENDED_SOAK") != "1":
        pytest.skip("Extended synthetic soak requires explicit opt-in")
    if tracemalloc.is_tracing():
        pytest.skip("Run this profile without pre-existing tracemalloc")

    app = create_app(
        Settings(
            app_env="test",
            security_mode="local",
            rate_limit_enabled=False,
            database_url="postgresql+asyncpg://fixture:fixture@localhost:5432/unused",
            openalex_api_key="synthetic-only",
            research_timeout_seconds=8.0,
        )
    )
    now = 0.0
    app.state.openalex_breaker = CircuitBreaker(clock=lambda: now)
    active = 0
    peak_active = 0
    provider_calls = 0
    failing = False
    holding = False
    entered = asyncio.Event()
    release = asyncio.Event()
    statuses: Counter[int] = Counter()
    checkpoints: list[int] = []
    diagnose = os.environ.get("EVIDENCEOS_PROFILE_ALLOCATIONS") == "1"
    buckets: Counter[str] = Counter()

    async def upstream(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak_active, provider_calls
        if request.url.host == "api.crossref.org":
            return httpx.Response(404)
        assert request.url.host == "api.openalex.org"
        provider_calls += 1
        active += 1
        peak_active = max(active, peak_active)
        try:
            if holding:
                if active == 4:
                    entered.set()
                await release.wait()
            if failing:
                return httpx.Response(503)
            return httpx.Response(200, json={"results": []})
        finally:
            active -= 1

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as mock,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        app.state.http_client = mock

        async def search(expected: int, detail: str = "") -> None:
            response = await client.get("/api/v1/academic/works", params={"query": "fixture"})
            assert response.status_code == expected
            assert response.headers["X-Request-ID"]
            if expected == 503:
                assert response.headers["Cache-Control"] == "no-store"
                assert int(response.headers["Retry-After"]) >= 1
                assert detail in response.json()["detail"]
            statuses[expected] += 1

        async def cycle(index: int) -> None:
            nonlocal holding, failing, now, entered, release
            entered = asyncio.Event()
            release = asyncio.Event()
            holding = True
            calls_before = provider_calls
            async with asyncio.TaskGroup() as group:
                for _ in range(4):
                    group.create_task(search(200))
                try:
                    await asyncio.wait_for(entered.wait(), timeout=5)
                    async with asyncio.TaskGroup() as rejected:
                        for _ in range(4):
                            rejected.create_task(search(503, "capacity"))
                    assert provider_calls == calls_before + 4
                    citation = await client.post(
                        "/api/v1/academic/citations/verify", json={"doi": "10.1000/example"}
                    )
                    assert citation.status_code == 200
                    assert citation.json()["status"] == "not_found_in_crossref"
                finally:
                    release.set()
            holding = False
            assert active == 0
            await search(200)
            if index % 5 == 0:
                failing = True
                for _ in range(3):
                    await search(502)
                calls_before = provider_calls
                await search(503, "temporarily unavailable")
                assert provider_calls == calls_before
                failing = False
                # Advance the injected monotonic clock, not wall time.
                now += 30
                await search(200)

        await search(200)
        statuses.clear()
        provider_calls = 0
        tracemalloc.start(1)
        started = perf_counter()
        try:
            gc.collect()
            before = tracemalloc.take_snapshot() if diagnose else None
            baseline, _ = tracemalloc.get_traced_memory()
            tracemalloc.reset_peak()
            async with asyncio.timeout(60 if cycles == 20 else 180):
                for index in range(1, cycles + 1):
                    await cycle(index)
                    if index % (cycles // 10) == 0:
                        gc.collect()
                        current, _ = tracemalloc.get_traced_memory()
                        checkpoints.append(current - baseline)
            current, peak = tracemalloc.get_traced_memory()
            if before is not None:
                after = tracemalloc.take_snapshot()
                for stat in after.compare_to(before, "filename"):
                    buckets[allocation_bucket(stat.traceback[0].filename)] += stat.size_diff
        finally:
            tracemalloc.stop()
        elapsed = perf_counter() - started

    outages = cycles // 5
    assert statuses == {200: 5 * cycles + outages, 503: 4 * cycles + outages, 502: 3 * outages}
    assert provider_calls == 5 * cycles + 4 * outages
    assert peak_active == 4
    assert active == 0
    assert len(checkpoints) == 10
    print(
        "EVIDENCEOS_RESILIENCE_CYCLES "
        + json.dumps(
            {
                "cycles": cycles,
                "academic_status_counts": dict(statuses),
                "crossref_successes": cycles,
                "injected_outages": outages,
                "provider_calls": provider_calls,
                "peak_provider_in_flight": peak_active,
                "elapsed_seconds_with_tracing": round(elapsed, 6),
                "peak_traced_bytes_above_baseline": peak - baseline,
                "final_traced_bytes_delta": current - baseline,
                "retained_deltas": checkpoints,
                "allocation_net_bytes_by_bucket": dict(buckets) if diagnose else None,
            },
            sort_keys=True,
        )
    )
