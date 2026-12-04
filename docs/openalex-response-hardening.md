# OpenAlex provider response hardening

OpenAlex and Crossref share the infrastructure-level bounded JSON transport,
without changing the academic search or citation provider ports. OpenAlex
uses a 4 MiB raw response limit because a search can return multiple works;
Crossref retains its 2 MiB limit for a single DOI. Both request identity
encoding, reject unexpected compression and redirects, check declared and
actual stream lengths, and close responses on completion or failure.

The existing EVIDENCEOS_RESEARCH_TIMEOUT_SECONDS setting supplies the overall
asynchronous network deadline (8 seconds by default). This is not a hard CPU
timeout for synchronous JSON decoding. No automatic retries are introduced.

Search results exceeding the requested count, individual titles exceeding
4,000 code points, or authorship lists exceeding 1,000 entries are rejected
as a provider error rather than silently truncated. Existing handling of
malformed optional fields and unusable records is retained. Noncanonical
OpenAlex work identifiers are skipped so arbitrary external URLs cannot be
exposed as OpenAlex work links; out-of-range years remain unknown. Only
a valid empty result array is explicitly interpreted as an empty provider
search (unusable records may also be filtered out). Upstream HTTP failures,
including 404 and 429, malformed JSON, invalid envelopes, deadline failures
and resource violations return the existing generic AcademicProviderError.

The OpenAlex exception suppresses the chained upstream exception in its
standard traceback because HTTPX errors can include an API key in the URL.
This is not a general log redaction mechanism. HTTP client logging and
observability configuration must still be reviewed before production.

Tests exercise a bounded mock stream at the exact byte boundary, oversized
streams with false lengths, cleanup, network deadline, redirects, HTTP
errors, malformed envelopes, result counts, metadata limits and safe work
links. Real OpenAlex compatibility, response-size distribution, global
concurrency, API-wide response limits, measured memory and latency budgets
remain separate acceptance requirements.
