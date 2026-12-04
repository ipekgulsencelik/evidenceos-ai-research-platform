# Crossref response hardening

Crossref lookup uses a streaming HTTP transport with a 2 MiB raw response
budget. The request advertises identity encoding and rejects unexpected
compression before reading the response stream. A valid declared content
length is checked before buffering, but the actual cumulative stream is
also checked independently. Oversized or malformed responses are rejected;
no metadata is silently truncated. Redirects are disabled for this provider.

An overall asynchronous network deadline uses the existing
EVIDENCEOS_RESEARCH_TIMEOUT_SECONDS setting (default 8 seconds). It includes
connection, headers and streaming reads; it is not a CPU preemption guarantee
for synchronous JSON decoding. The response context closes the stream on
failure or cancellation. HTTP 404 alone maps to absence in Crossref.
Other HTTP failures, timeout, malformed JSON (including null), excessively
nested JSON and response-size violations surface as the existing generic
AcademicProviderError, mapped to HTTP 502. No automatic provider retries
or additional paid calls are introduced. The existing strict DOI/title and
structured-author verification rules remain in force.

The regression tests use HTTPX mock transports and tracked asynchronous
streams to exercise header rejection, false or absent lengths, exact byte
boundaries, stream cleanup, timeout, malformed JSON and redirect rejection.
Ordinary CI does not verify live Crossref compatibility. This is a provider
response transport limit, not an API-wide response limit, JSON object heap
limit, circuit breaker, or measured concurrency benchmark. OpenAlex and other
providers remain separate follow-up work.
