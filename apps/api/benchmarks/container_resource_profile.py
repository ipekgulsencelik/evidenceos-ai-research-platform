"""Isolated Linux container benchmark: synthetic in-process ASGI requests only."""

import asyncio
import json
import logging.config
from pathlib import Path
from time import perf_counter

import httpx

from evidenceos.infrastructure.config import Settings
from evidenceos.presentation.api.app import create_app

CGROUP = Path("/sys/fs/cgroup")
MEMORY_LIMIT = 256 * 1024 * 1024


def cgroup_number(name: str) -> int:
    return int((CGROUP / name).read_text(encoding="ascii").strip())


def counters(name: str) -> dict[str, int]:
    return {
        key: int(value)
        for key, value in (
            line.split() for line in (CGROUP / name).read_text(encoding="ascii").splitlines()
        )
    }


def rss_bytes() -> int:
    for line in Path("/proc/self/status").read_text(encoding="ascii").splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) * 1024
    raise RuntimeError("Process RSS unavailable")


async def profile() -> None:
    # Fail closed outside the intended cgroup-v2 resource envelope.
    assert cgroup_number("memory.max") == MEMORY_LIMIT
    assert cgroup_number("memory.swap.max") == 0
    assert (CGROUP / "cpu.max").read_text(encoding="ascii").split() == ["100000", "100000"]
    assert cgroup_number("pids.max") == 64
    app = create_app(
        Settings(
            app_env="test",
            security_mode="local",
            rate_limit_enabled=False,
            database_url="postgresql+asyncpg://fixture:fixture@localhost:5432/unused",
            openalex_api_key="synthetic-only",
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
                        for author in range(10)
                    ],
                }
                for index in range(25)
            ]
        }
    ).encode("utf-8")
    active = 0
    peak_active = 0

    async def upstream(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak_active
        assert request.url.host == "api.openalex.org"
        active += 1
        peak_active = max(peak_active, active)
        try:
            await asyncio.sleep(0.01)
            return httpx.Response(200, content=payload)
        finally:
            active -= 1

    async with (
        httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as mock,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        app.state.http_client = mock

        async def request_once() -> int:
            response = await client.get(
                "/api/v1/academic/works", params={"query": "fixture", "limit": 25}
            )
            assert response.status_code == 200
            results = response.json()
            assert len(results) == 25
            assert all(len(work["author_details"]) == 10 for work in results)
            return len(response.content)

        await request_once()
        cpu_before = counters("cpu.stat")
        events_before = counters("memory.events")
        rss_before = rss_bytes()
        cgroup_before = cgroup_number("memory.current")
        started = perf_counter()
        checkpoints = []
        response_bytes = 0
        async with asyncio.timeout(60):
            for wave in range(1, 101):
                async with asyncio.TaskGroup() as group:
                    tasks = [group.create_task(request_once()) for _ in range(4)]
                response_bytes += sum(task.result() for task in tasks)
                del tasks, group
                if wave % 10 == 0:
                    checkpoints.append(
                        {
                            "wave": wave,
                            "rss_bytes": rss_bytes(),
                            "cgroup_memory_bytes": cgroup_number("memory.current"),
                        }
                    )
        elapsed = perf_counter() - started
        cpu_after = counters("cpu.stat")
        events_after = counters("memory.events")
        assert active == 0
        assert peak_active == 4
        assert events_after["oom"] == events_before["oom"]
        assert events_after["oom_kill"] == events_before["oom_kill"]
        assert len(checkpoints) == 10
        report = {
            "scenario": "synthetic_container_populated_asgi",
            "requests": 400,
            "response_bytes": response_bytes,
            "peak_upstream_in_flight": peak_active,
            "wall_seconds": round(elapsed, 6),
            "requests_per_second": round(400 / elapsed, 3),
            "cgroup_cpu_usage_usec_delta": cpu_after["usage_usec"] - cpu_before["usage_usec"],
            "cgroup_cpu_throttled_usec_delta": (
                cpu_after["throttled_usec"] - cpu_before["throttled_usec"]
            ),
            "rss_baseline_bytes": rss_before,
            "rss_final_bytes": rss_bytes(),
            "cgroup_baseline_bytes": cgroup_before,
            "cgroup_final_bytes": cgroup_number("memory.current"),
            "cgroup_lifetime_peak_bytes": cgroup_number("memory.peak"),
            "memory_limit_bytes": MEMORY_LIMIT,
            "oom_events_delta": events_after["oom"] - events_before["oom"],
            "checkpoints": checkpoints,
        }
    print("EVIDENCEOS_CONTAINER_PROFILE " + json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    logging.config.dictConfig(json.loads(Path("/app/logging.json").read_text(encoding="utf-8")))
    asyncio.run(profile())
