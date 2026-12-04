"""Bounded real HTTP storage and quota workload against disposable Compose services."""

import asyncio
import json
import math
from collections import Counter
from time import perf_counter
from uuid import UUID

import httpx


def percentiles(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    return {
        name: round(ordered[math.ceil(len(ordered) * fraction) - 1], 3)
        for name, fraction in (("p50_ms", 0.5), ("p95_ms", 0.95), ("p99_ms", 0.99))
    }


async def run() -> None:
    # Fixed internal destinations and fixture-only credentials.
    async with (
        httpx.AsyncClient(base_url="http://web:3000", trust_env=False, timeout=8) as web,
        httpx.AsyncClient(base_url="http://api:8000", trust_env=False, timeout=8) as api,
    ):
        denied = await web.get("/api/projects")
        assert denied.status_code == 401
        assert denied.headers["Cache-Control"] == "no-store"
        assert (await api.get("/api/v1/projects")).status_code == 401
        auth = httpx.BasicAuth("fixture", "synthetic-stack-web-password-not-a-secret")
        path = "/api/projects"
        created: dict[str, str] = {}
        samples: dict[str, list[tuple[int, float]]] = {
            "create": [],
            "read": [],
            "quota": [],
        }

        async def create(index: int) -> None:
            title = f"Synthetic storage project {index}"
            start = perf_counter()
            response = await web.post(path, auth=auth, json={"title": title, "domain": "academic"})
            elapsed = (perf_counter() - start) * 1000
            assert response.status_code == 201
            assert response.headers["Cache-Control"] == "no-store"
            project = response.json()
            assert project["title"] == title
            assert project["domain"] == "academic"
            created[str(UUID(project["id"]))] = title
            samples["create"].append((response.status_code, elapsed))

        async def read(phase: str) -> None:
            start = perf_counter()
            response = await web.get(path, auth=auth)
            elapsed = (perf_counter() - start) * 1000
            assert response.headers["Cache-Control"] == "no-store"
            if response.status_code == 200:
                assert {item["id"]: item["title"] for item in response.json()} == created
            else:
                assert phase == "quota"
                assert response.status_code == 429
                assert 1 <= int(response.headers["Retry-After"]) <= 60
            samples[phase].append((response.status_code, elapsed))

        # Complete well within the 60-second Redis window; fail on slow runs
        # rather than allowing a quota reset to invalidate the experiment.
        started = perf_counter()
        durations: dict[str, float] = {}
        async with asyncio.timeout(35):
            for base in (0, 4):
                async with asyncio.TaskGroup() as group:
                    for index in range(base, base + 4):
                        group.create_task(create(index))
            durations["create"] = perf_counter() - started
            assert len(created) == 8
            start = perf_counter()
            for _ in range(6):
                async with asyncio.TaskGroup() as group:
                    for _ in range(4):
                        group.create_task(read("read"))
            durations["read"] = perf_counter() - start
            start = perf_counter()
            async with asyncio.TaskGroup() as group:
                for _ in range(16):
                    group.create_task(read("quota"))
            durations["quota"] = perf_counter() - start
            assert (await web.get(path, auth=auth)).status_code == 429
        assert perf_counter() - started < 35

    expected = {"create": {201: 8}, "read": {200: 24}, "quota": {200: 8, 429: 8}}
    report = {}
    for phase, values in samples.items():
        counts = Counter(status for status, _ in values)
        assert counts == expected[phase]
        report[phase] = {
            "status_counts": dict(counts),
            "wall_seconds": round(durations[phase], 6),
            "requests_per_second": round(len(values) / durations[phase], 3),
            "latency_by_status": {
                str(status): percentiles([ms for code, ms in values if code == status])
                for status in counts
            },
        }
    print(
        "EVIDENCEOS_FULL_STACK_LOAD "
        + json.dumps(
            {
                "scenarios": report,
                "measured_requests": 48,
                "persisted_projects": 8,
                "verified_quota": 40,
                "additional_quota_rejection": 1,
                "unauthenticated_rejections": 2,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    asyncio.run(run())
