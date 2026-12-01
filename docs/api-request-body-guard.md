# API-wide bounded HTTP request body guard

**Status: implemented API middleware; production deployment is not configured.**
The API has its own **10 MiB** maximum request-body budget in addition to
the already-existing, opt-in [Nginx ingress reference](https-ingress-reference.md)
(also capped at 10 MiB). The research PDF extractor still has an independent
**8 MiB PDF limit**, maximum 30 pages and text limits.

## Behavior and trust boundary

`apps/api/src/evidenceos/presentation/api/body_guard.py` defines
`RequestBodyGuard`, a **pure ASGI middleware** registered by the
FastAPI factory before route parsing, authentication dependencies and
multipart processing.

- Rejects an advertised `Content-Length` greater than 10 MiB
  **before receiving its body**, returning 413.
- Counts **actual bytes received** even when the request is streamed
  with no `Content-Length`; rejects more than 10 MiB with 413.
- Rejects duplicate, non-decimal or inconsistent length headers, or
  contradictory `Transfer-Encoding` and `Content-Length` values,
  with 400. Only explicitly supported `chunked` transfer framing is
  allowed if exposed to ASGI; the HTTP server normally handles this
  transfer framing before middleware.
- Rejects an unsupported `Content-Encoding`, rather than accepting
  a compressed body whose post-decompression size this middleware
  cannot safely calculate.
- Uses a bounded 256 KiB memory buffer that spills to a temporary file
  when necessary; accepted content is replayed unchanged in 64 KiB
  frames to FastAPI. The temporary file is closed when the request
  completes. Requests exceeding the limit do **not** reach application
  route handlers or multipart parsing.
- Limits extreme fragmentation to 65,536 ASGI request frames per request;
  disconnected clients do not reach handlers.
- Error bodies have only fixed generic messages and `Cache-Control:
  no-store`. No request body, headers, query, credentials or user text
  is written to application logs by this guard.
- Existing request ID and privacy-minimized completion telemetry
  cover the new API 400/413 responses.

The **temporary directory is a security dependency**. For any later
deployment that handles personal/confidential data, configure and verify
encrypted, private, capacity-limited ephemeral storage for spill files.
The size limit bounds one request, **not** aggregate simultaneous
temporary storage, per-IP upload budget or connection duration.
Ingress timeout, connection, upload and rate limits plus monitored
resource ceilings remain required. The guard reads before authentication,
so it is not a substitute for a trustworthy, pre-application edge/WAF.

## Validation

The API's existing CI `quality` job runs Ruff, mypy and pytest over
`apps/api/tests`. New `test_request_body_guard.py` cases cover:

- Exact-budget byte-for-byte replay and small chunked uploads.
- Advertised and actual oversize without revealing body content.
- Missing, duplicate, conflicting, invalid, understated and
  overstated Content-Length framing.
- Unsupported compressed Content-Encoding.
- Client disconnects, empty input and invalid guard settings.
- An actual FastAPI request over the cap returning 413 **before
  authentication**, and continued success for the normal public
  health probe with request-ID middleware.

```powershell
cd apps/api
uv run pytest tests/test_request_body_guard.py -v
uv run ruff check .
uv run mypy
```

**Production remains unapproved.** There is no deployed public ingress,
trusted TLS origin, managed PostgreSQL/KMS/backup provider, independent
security review, traffic budget/DoS capacity assessment, real monitoring
or proven RPO/RTO recovery in the repository. A passing local request
size test is necessary defense-in-depth, **not** evidence that the
service is safe to expose to the internet.
