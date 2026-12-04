"""Finite populated-result allocation profile using only synthetic ASGI traffic."""

import asyncio
import gc
import json
import tracemalloc

import httpx
import pytest

from evidenceos.infrastructure.config import Settings
from evidenceos.presentation.api.app import create_app


@pytest.mark.asyncio
async def test_populated_academic_response_memory_profile() -> None:
    concurrency = 4
    waves = 5
    works = 25
    authors_per_work = 10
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
    payload = json.dumps(
        {
            "results": [
                {
                    "id": f"https://openalex.org/W{index + 1}",
                    "display_name": f"Synthetic research title {index + 1}",
                    "publication_year": 2025,
                    "authorships": [
                        {"author": {"display_name": f"Synthetic Author {author + 1}"}}
                        for author in range(authors_per_work)
                    ],
                }
                for index in range(works)
            ]
        }
    ).encode("utf-8")

    async def upstream(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.openalex.org"
        return httpx.Response(200, content=payload)

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as mock,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        app.state.http_client = mock

        async def request_once() -> int:
            response = await client.get(
                "/api/v1/academic/works", params={"query": "fixture", "limit": works}
            )
            assert response.status_code == 200
            results = response.json()
            assert len(results) == works
            assert all(len(result["author_details"]) == authors_per_work for result in results)
            return len(response.content)

        # Warm the real route and validators before measuring. No response
        # objects or parsed result graphs are retained by the measurement loop.
        await request_once()
        if tracemalloc.is_tracing():
            pytest.skip("Run allocation profile without pre-existing tracemalloc")
        tracemalloc.start(1)
        try:
            gc.collect()
            baseline, _ = tracemalloc.get_traced_memory()
            tracemalloc.reset_peak()
            retained_by_wave: list[int] = []
            total_response_bytes = 0
            async with asyncio.timeout(30):
                for _ in range(waves):
                    async with asyncio.TaskGroup() as group:
                        tasks = [group.create_task(request_once()) for _ in range(concurrency)]
                    total_response_bytes += sum(task.result() for task in tasks)
                    del tasks, group
                    gc.collect()
                    current, _ = tracemalloc.get_traced_memory()
                    retained_by_wave.append(current - baseline)
            current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        # Confirm that all operations drained and the provider is still available.
        assert await request_once() > 0

    assert total_response_bytes > 0
    assert peak >= current >= 0
    report = {
        "scenario": "synthetic_populated_academic_allocations",
        "concurrency": concurrency,
        "waves": waves,
        "requests": waves * concurrency,
        "works_per_response": works,
        "authors_per_work": authors_per_work,
        "upstream_payload_bytes": len(payload),
        "total_response_bytes": total_response_bytes,
        "baseline_traced_bytes": baseline,
        "peak_traced_bytes_above_baseline": peak - baseline,
        "final_traced_bytes_delta": current - baseline,
        "traced_bytes_delta_after_each_wave": retained_by_wave,
    }
    print("EVIDENCEOS_SYNTHETIC_MEMORY " + json.dumps(report, sort_keys=True))
