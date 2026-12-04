# Isolated API container resource profile

The Docker CI job runs the built production-dependency API image with a
read-only mounted benchmark script, no external network, read-only root
filesystem, all Linux capabilities dropped, no-new-privileges, 64 PID
limit, one CPU quota, 256 MiB memory limit and no swap. The normal image
entrypoint is replaced by Python for this diagnostic only. The script
requires Linux cgroup v2 and verifies the selected limits. CI additionally
enforces a 90-second command deadline and cleans up the named container.

The benchmark creates the real FastAPI app with synthetic local settings,
uses its actual provider adapter, response serialization and middleware,
and injects httpx.MockTransport. It does not run the ASGI server or app
lifespan, access a socket, use PostgreSQL, Redis, OIDC, Next.js, real
credentials, or contact any provider. Image logging configuration is
loaded, unlike earlier pytest-based allocation experiments.

After one unmeasured warm-up request, 100 waves of four requests each
retrieve 25 synthetic works with ten authors per work. The upstream
fixture waits 10 milliseconds per call. The measured workload comprises
400 successful responses; structural assertions check the result shape,
peak of four provider operations, zero active operations on completion
and no new cgroup OOM events. The workload has a cooperative 60-second
deadline in addition to the CI command deadline.

A single EVIDENCEOS_CONTAINER_PROFILE JSON record includes sampled process
RSS from /proc/self/status, cgroup memory.current and lifetime memory.peak,
baseline/final samples, ten drained-wave checkpoints, CPU usage and
throttled time deltas from cpu.stat, response bytes, wall time and
throughput. The lifetime peak includes interpreter and application
startup, not just the measured interval. RSS samples are not a peak RSS
measurement; cgroup memory includes memory other than process RSS.
No tracemalloc or pytest instrumentation is enabled in this container.

These are single-run diagnostic measurements, not production SLOs.
The 256 MiB and one-CPU limits are initial test policies, not recommended
production sizing. A passing run does not validate sustained production
load, real HTTP server behavior, database or external provider behavior,
or prove absence of leaks. The benchmark requires cgroup v2 support
including memory.peak; incompatible runners fail rather than silently
substitute metrics. Production deployment, representative workloads,
long-duration tests, and independent security review remain separate gates.
