# Repeated synthetic academic resilience cycles

Run from apps/api using locked dependencies:

```powershell
uv run pytest -s tests/test_academic_resilience_cycles.py
```

Opt-in extended run (PowerShell):

```powershell
$env:EVIDENCEOS_RUN_EXTENDED_SOAK = "1"
try { uv run pytest -s tests/test_academic_resilience_cycles.py } finally {
    Remove-Item Env:EVIDENCEOS_RUN_EXTENDED_SOAK
}
```

The default runs 20 cycles; the explicit extended case runs 200 additional
cycles. Each cycle holds four OpenAlex operations at a controlled barrier,
rejects four additional requests without provider calls, verifies Crossref
still answers, drains the accepted requests and verifies admission again.
Every fifth cycle injects three real adapter failures using mock HTTP 503s,
asserts that the circuit rejects without calling the upstream, advances a
fake monotonic clock by 30 seconds, and verifies recovery. No real outage
duration is measured. Requests traverse the real ASGI application but use
fixed MockTransport, no lifespan, network, database, real credentials,
Redis, OIDC, Next.js or customer data.

Expected measured OpenAlex counts for 20 cycles: 104 HTTP 200, 84 HTTP 503
(80 capacity and 4 circuit), 12 HTTP 502, 116 upstream operations, and
20 additional successful Crossref HTTP responses (valid DOI absence).
For 200 cycles: 1,040 HTTP 200, 840 HTTP 503, 120 HTTP 502, 1,160 upstream
operations and 200 additional Crossref responses. An unmeasured warm-up
precedes the cycles. All counts and four-operation peak are assertions.

The JSON report records status counts, elapsed wall time with tracing,
peak traced Python bytes, final allocation delta and ten post-GC
checkpoints. No payload or raw allocation traces are emitted.
There is a cooperative 60-second default / 180-second extended timeout;
barriers also have explicit deadlines. The separate CI run reports the
20-cycle case without coverage instrumentation. The extended run is
opt-in only and is not automatically executed in CI.

These finite repeated cycles are not a production soak, network stress,
or worst-case memory test. The synthetic recovery clock does not prove
real recovery latency. Tracemalloc and forced GC change workload timing;
do not compare its elapsed time to the uninstrumented load benchmark.
Checkpoints alone do not establish a leak or prove memory stability.
Native memory, RSS, sustained wall-clock tests, actual deployed
authentication and storage, container-level limits, representative data
sizes and independent production review remain outstanding.
