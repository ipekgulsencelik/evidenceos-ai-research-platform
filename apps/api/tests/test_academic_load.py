"""Finite synthetic academic API load; no network or actual provider credentials."""

import asyncio
import json
import math
from collections import Counter
from dataclasses import dataclass
from time import perf_counter, process_time

import httpx
import pytest

from evidenceos.infrastructure.config import Settings
from evidenceos.presentation.api.app import create_app


@dataclass(frozen=True)
class Sample:
    status: int
    elapsed_ms: float


def percentile(values: list[float], fraction: float) -> float:
    """Nearest-rank percentile, including the slowest observation at p100."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]


def summarize(samples: list[Sample]) -> dict[str, float]:
    values = [sample.elapsed_ms for sample in samples]
    return {
        "p50_ms": round(percentile(values, 0.50), 3),
        "p95_ms": round(percentile(values, 0.95), 3),
        "p99_ms": round(percentile(values, 0.99), 3),
    }


def test_nearest_rank() -> None:
    values = [float(value) for value in range(1, 101)]
    assert percentile(values, 0.50) == 50
    assert percentile(values, 0.95) == 95
    assert percentile(values, 0.99) == 99


@pytest.mark.asyncio
@pytest.mark.parametrize("concurrency", [2, 12])
async def test_synthetic_academic_load(concurrency: int) -> None:
    waves = 5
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
    active = 0
    peak = 0
    upstream_calls = 0

    async def upstream(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak, upstream_calls
        assert request.url.host == "api.openalex.org"
        upstream_calls += 1
        active += 1
        peak = max(peak, active)
        try:
            # Synthetic transport latency; not a measured external provider SLA.
            await asyncio.sleep(0.025)
            return httpx.Response(200, json={"results": []})
        finally:
            active -= 1

    samples: list[Sample] = []
    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as mock,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        app.state.http_client = mock

        async def request_once() -> Sample:
            started = perf_counter()
            response = await client.get("/api/v1/academic/works", params={"query": "fixture"})
            elapsed = (perf_counter() - started) * 1000
            assert response.headers["X-Request-ID"]
            if response.status_code == 200:
                assert response.json() == []
            else:
                assert response.status_code == 503
                assert response.headers["Retry-After"] == "1"
                assert response.headers["Cache-Control"] == "no-store"
                assert "capacity" in response.json()["detail"]
            return Sample(response.status_code, elapsed)

        started = perf_counter()
        cpu_started = process_time()
        async with asyncio.timeout(15):
            for _ in range(waves):
                async with asyncio.TaskGroup() as group:
                    tasks = [group.create_task(request_once()) for _ in range(concurrency)]
                samples.extend(task.result() for task in tasks)
        elapsed_seconds = perf_counter() - started
        cpu_seconds = process_time() - cpu_started
        counts = Counter(sample.status for sample in samples)
        accepted = [sample for sample in samples if sample.status == 200]
        rejected = [sample for sample in samples if sample.status == 503]
        assert len(samples) == waves * concurrency
        assert len(accepted) == upstream_calls
        assert 1 <= peak <= min(concurrency, 4)
        assert active == 0
        if concurrency == 2:
            assert not rejected
        # A fully drained wave must not leave capacity or circuit state stranded.
        assert (await request_once()).status == 200

    report = {
        "scenario": "synthetic_asgi_openalex",
        "concurrency": concurrency,
        "waves": waves,
        "requests": len(samples),
        "status_counts": dict(counts),
        "overload_fraction": round(len(rejected) / len(samples), 4),
        "peak_upstream_in_flight": peak,
        "elapsed_seconds": round(elapsed_seconds, 6),
        "process_cpu_seconds": round(cpu_seconds, 6),
        "requests_per_second": round(len(samples) / elapsed_seconds, 3),
        "successful_requests_per_second": round(len(accepted) / elapsed_seconds, 3),
        "all_latency": summarize(samples),
        "success_latency": summarize(accepted),
        "overload_latency": summarize(rejected) if rejected else None,
    }
    print("EVIDENCEOS_SYNTHETIC_LOAD " + json.dumps(report, sort_keys=True))
