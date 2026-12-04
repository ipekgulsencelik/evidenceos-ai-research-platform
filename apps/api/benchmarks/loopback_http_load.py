"""Bounded real HTTP/1.1 load against Uvicorn on container loopback only."""

import asyncio
import json
import math
import socket
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter

import httpx
import uvicorn

from evidenceos.infrastructure.config import Settings
from evidenceos.presentation.api.app import create_app

TOKEN = "synthetic-http-benchmark-token-not-a-secret"
CGROUP = Path("/sys/fs/cgroup")


def percentiles(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {
        name: round(ordered[math.ceil(len(ordered) * quantile) - 1], 3)
        for name, quantile in (("p50_ms", 0.5), ("p95_ms", 0.95), ("p99_ms", 0.99))
    }


async def run() -> None:
    assert (CGROUP / "memory.max").read_text().strip() == "268435456"
    assert (CGROUP / "memory.swap.max").read_text().strip() == "0"
    assert (CGROUP / "cpu.max").read_text().split() == ["100000", "100000"]
    assert (CGROUP / "pids.max").read_text().strip() == "64"
    app = create_app(
        Settings(
            app_env="test",
            security_mode="service_token",
            api_service_token=TOKEN,
            database_url="postgresql+asyncpg://fixture:fixture@localhost:5432/unused",
            openalex_api_key="synthetic-only",
            rate_limit_enabled=False,
        )
    )
    active = 0
    peak = 0
    calls = 0
    holding = False
    entered = asyncio.Event()
    release = asyncio.Event()

    async def upstream(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak, calls
        if request.url.host == "api.crossref.org":
            return httpx.Response(404)
        assert request.url.host == "api.openalex.org"
        calls += 1
        active += 1
        peak = max(peak, active)
        try:
            if holding:
                if active == 4:
                    entered.set()
                await release.wait()
            else:
                await asyncio.sleep(0.01)
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "https://openalex.org/W123",
                            "display_name": "Synthetic research title",
                            "publication_year": 2025,
                        }
                    ]
                },
            )
        finally:
            active -= 1

    original_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def fixture_lifespan(application):
        async with original_lifespan(application):
            original_client = application.state.http_client
            async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as mock:
                application.state.http_client = mock
                try:
                    yield
                finally:
                    application.state.http_client = original_client

    app.router.lifespan_context = fixture_lifespan
    samples: dict[str, list[tuple[int, float]]] = {"normal": [], "burst": []}
    async with asyncio.timeout(60):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(32)
            port = listener.getsockname()[1]
            server = uvicorn.Server(
                uvicorn.Config(
                    app,
                    host="127.0.0.1",
                    port=port,
                    http="h11",
                    lifespan="on",
                    proxy_headers=False,
                    log_config="/app/logging.json",
                    timeout_graceful_shutdown=5,
                )
            )
            task = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(10):
                    while not server.started:
                        if task.done():
                            await task
                            raise RuntimeError("Server exited before startup")
                        await asyncio.sleep(0.01)
                async with httpx.AsyncClient(
                    base_url=f"http://127.0.0.1:{port}",
                    trust_env=False,
                    timeout=5,
                    limits=httpx.Limits(max_connections=16, max_keepalive_connections=16),
                ) as client:
                    path = "/api/v1/academic/works"
                    params = {"query": "fixture"}
                    headers = {"Authorization": f"Bearer {TOKEN}"}
                    denied = await client.get(path, params=params)
                    assert denied.status_code == 401
                    assert denied.headers["Cache-Control"] == "no-store"
                    assert calls == 0

                    async def search(expected: int, phase: str | None = None) -> None:
                        started = perf_counter()
                        response = await client.get(path, params=params, headers=headers)
                        elapsed = (perf_counter() - started) * 1000
                        assert response.http_version == "HTTP/1.1"
                        assert response.status_code == expected
                        assert response.headers["X-Request-ID"]
                        if expected == 200:
                            assert response.json()[0]["source_id"] == "https://openalex.org/W123"
                        else:
                            assert response.headers["Retry-After"] == "1"
                            assert response.headers["Cache-Control"] == "no-store"
                            assert "capacity" in response.json()["detail"]
                        if phase is not None:
                            samples[phase].append((expected, elapsed))

                    await search(200)
                    calls = 0
                    started = perf_counter()
                    for _ in range(20):
                        async with asyncio.TaskGroup() as group:
                            for _ in range(4):
                                group.create_task(search(200, "normal"))
                    normal_seconds = perf_counter() - started
                    started = perf_counter()
                    for _ in range(5):
                        entered = asyncio.Event()
                        release = asyncio.Event()
                        holding = True
                        before = calls
                        async with asyncio.TaskGroup() as group:
                            for _ in range(4):
                                group.create_task(search(200, "burst"))
                            try:
                                await asyncio.wait_for(entered.wait(), timeout=3)
                                async with asyncio.TaskGroup() as excess:
                                    for _ in range(8):
                                        excess.create_task(search(503, "burst"))
                                assert calls == before + 4
                                citation = await client.post(
                                    "/api/v1/academic/citations/verify",
                                    headers=headers,
                                    json={"doi": "10.1000/example"},
                                )
                                assert citation.status_code == 200
                                assert citation.json()["status"] == "not_found_in_crossref"
                            finally:
                                release.set()
                        holding = False
                        assert active == 0
                    burst_seconds = perf_counter() - started
                    assert calls == 100
                    assert peak == 4
                    await search(200)
            finally:
                server.should_exit = True
                await asyncio.wait_for(task, timeout=10)
    assert not server.started or task.done()
    assert active == 0
    report = {}
    for phase, seconds in (("normal", normal_seconds), ("burst", burst_seconds)):
        values = samples[phase]
        counts = Counter(status for status, _ in values)
        assert counts == ({200: 80} if phase == "normal" else {200: 20, 503: 40})
        report[phase] = {
            "status_counts": dict(counts),
            "wall_seconds": round(seconds, 6),
            "requests_per_second": round(len(values) / seconds, 3),
            "successful_requests_per_second": round(counts[200] / seconds, 3),
            "success_latency": percentiles([ms for status, ms in values if status == 200]),
            "overload_latency": (
                percentiles([ms for status, ms in values if status == 503])
                if counts[503]
                else None
            ),
        }
    print(
        "EVIDENCEOS_LOOPBACK_HTTP "
        + json.dumps(
            {
                "scenarios": report,
                "peak_upstream_in_flight": peak,
                "measured_search_provider_calls": 100,
                "crossref_successes": 5,
                "unauthenticated_rejected": 1,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    asyncio.run(run())
