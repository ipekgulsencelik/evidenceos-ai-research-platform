# Synthetic academic API load baseline

This benchmark exercises the actual FastAPI academic search route,
request/response middleware and OpenAlex adapter, bulkhead and circuit
breaker, using httpx ASGITransport and a fixed MockTransport. No socket
connection, live API call, actual provider key, database operation, or
customer data is required. It does not start the app lifespan, Redis,
OIDC, PostgreSQL, Next.js, Uvicorn or ingress.

## Run

From apps/api with locked dependencies:

```powershell
uv sync --locked
uv run pytest -s tests/test_academic_load.py
```

CI also runs this command separately without coverage instrumentation.
The finite scenarios submit five drained waves of 2 or 12 concurrent
requests (10 and 60 measured requests, respectively). Each admitted mock
provider operation has a 25 ms synthetic delay and an empty result.
There is a 15 second cooperative timeout for the measured waves.
A separate unmeasured recovery request verifies admission after draining.

## Report

Each scenario prints one EVIDENCEOS_SYNTHETIC_LOAD JSON record in CI logs:

- HTTP status counts, overload fraction and peak upstream in-flight calls.
- Elapsed wall time, process CPU time, total and successful requests/second.
- Nearest-rank P50/P95/P99 milliseconds for all requests, successful
  requests and overload responses separately (null when no overload).

The structural assertions check only valid success or capacity 503,
safe retry hints and request IDs, one upstream call per admitted request,
the provider concurrency ceiling of four, released capacity, and no
rejection at concurrency two. At concurrency twelve the exact overload
count depends on scheduling; the deterministic saturation test in
test_provider_bulkhead.py independently proves fail-fast rejection.
There is no machine-specific latency or throughput pass threshold.
Small samples make P99 especially sensitive to outliers. CPU time is
process-wide, not container CPU utilization. No RSS/heap measurement
is collected yet. The additional test run is not a soak or a stress
test, and no real network, database, authentication, PDF or LLM path
is measured. CI runner metrics are informational, not production SLOs.

For production acceptance, define representative workloads and data sizes,
resource metrics, repeated steady-state and burst tests, long-running
soak and fault-injection tests, and deployment-specific pass thresholds.
Use a disposable isolated staging environment; no live customer data
or paid provider workload without explicit authorization.
