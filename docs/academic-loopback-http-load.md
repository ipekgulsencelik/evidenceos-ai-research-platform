# Real HTTP loopback academic load benchmark

The Docker CI job runs the built API image with a read-only benchmark
mount, network none, no published ports, all capabilities dropped,
no-new-privileges, 256 MiB memory, no swap, one CPU quota, and a 64 PID
limit. The script verifies the cgroup v2 limits and binds an ephemeral
IPv4 port on 127.0.0.1 only. A real Uvicorn server (h11 HTTP/1.1) handles
requests over TCP loopback using the actual FastAPI application and image
logging configuration. The HTTP client has bounded connections and
timeouts and ignores proxy environment variables.

The script wraps the real app lifespan to replace the external provider
HTTP client with MockTransport during the workload. It uses a synthetic
service token, verifies that an unauthenticated request is rejected
before any provider call, and validates a successful warm-up. There are
no external network requests, actual provider credentials or database
queries. The original lifespan initializes and disposes its lazy engine
and HTTP client; the benchmark does not exercise PostgreSQL, Redis,
OIDC, the Next.js BFF, ingress, or public TLS.

## Measured workload

- Normal phase: 20 drained waves of four parallel requests (80 HTTP 200).
- Burst phase: five cycles with four admitted requests held at a barrier,
  eight additional requests rejected with capacity 503, and one successful
  Crossref verification of a missing DOI before releasing the barrier.
  Exact search counts: 20 HTTP 200, 40 HTTP 503, and five Crossref HTTP 200.
- An unmeasured recovery request confirms admission after the bursts.

The test asserts a maximum of four simultaneous OpenAlex operations,
exact provider invocation counts, no calls on unauthorized or overload
requests, request IDs, Retry-After and no-store headers on rejections,
valid response shape, HTTP/1.1, and graceful shutdown. Deadlines bound
startup, the request phases, and teardown; the Docker command has an
additional 90-second deadline and cleanup trap.

One EVIDENCEOS_LOOPBACK_HTTP JSON record reports search status counts,
wall time, total and successful requests per second, and nearest-rank
P50/P95/P99 latency separately for accepted and rejected requests. Burst
latencies intentionally include the barrier hold, and burst wall time
includes the independent Crossref requests. These are not directly
comparable with the earlier in-process ASGI baseline. The client and
server share a process and resource budget; this is a short synthetic
diagnostic, not deployment-level throughput or a production SLO.
The 256 MiB resource envelope is a test policy rather than production
sizing. No actual deployment or paid provider usage is authorized.
