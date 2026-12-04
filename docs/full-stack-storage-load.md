# Disposable full-stack storage load

CI runs the built API and Next.js images alongside pinned PostgreSQL and
Redis images in a separately named Compose project. The internal network
has no host port publications; no application .env or existing database is
used. PostgreSQL uses temporary storage; Redis persistence is disabled.
Only fixed synthetic credentials are configured. The migration service
applies the real Alembic migrations and the readiness checks gate startup.
The benchmark runs in a separate container and uses real HTTP between
the load generator, Next.js BFF, and FastAPI, plus real database and Redis
connections. No external provider call is made.

The test first checks unauthenticated requests against both boundaries,
then uses legacy single-operator Basic authentication at the BFF and
service-token authentication at the API. Its 48 measured requests are:

- Eight concurrent project creations in two waves of four; all must return 201.
- Twenty-four project list requests in six waves of four; each must return
  exactly the eight created project IDs and titles.
- Sixteen concurrent list requests with eight remaining Redis quota slots;
  exactly eight must succeed and eight must return 429 with Retry-After
  and no-store. An additional request must also be rejected.

All measured phases finish within 35 seconds so the 60-second fixed quota
window cannot reset during the test. No automatic retries are made. The
benchmark reports per-phase status counts, wall time, RPS, and nearest-rank
P50/P95/P99 latencies separately for each HTTP status. A timeout or mismatch
fails CI. The CI command uses a unique project name, timeouts and a cleanup
trap scoped to that disposable project.

This is a small storage-path integration load test, not a capacity
benchmark for production. It does not cover OIDC login or sessions,
TLS, multi-tenant users, multi-replica workloads, real provider calls,
PDF or LLM processing, long-duration soak, resource sizing or backup
recovery. Basic authentication is used only on the isolated test network;
it is not a recommendation for publicly accessible deployment. Do not run
this workload against a real database or use actual credentials.
