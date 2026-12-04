# Gateway response protection

All Next.js route handlers using callBackend share a 16 MiB backend JSON
response budget and a 65,536-chunk ceiling. The gateway requests identity
encoding, rejects unexpected content encoding and malformed or oversized
declared lengths, checks actual bytes during consumption, and validates a
declared length against the final byte count. JSON is parsed only after the
complete bounded UTF-8 stream has been decoded. Invalid UTF-8, framing,
JSON, oversized responses and exhausted chunk budgets produce a generic 502
without exposing raw upstream data. Early failure requests stream
cancellation and releases the reader lock; cancellation does not delay
the error response. Existing authenticated transport, cache policy,
timeout selection, valid error details, Retry-After whitelist and bodyless
204 handling remain unchanged.

The limit is deliberately larger than an individual provider response to
allow aggregated research collections and bibliographies. It is a
conservative initial policy, not measured capacity. A legitimate very
large collection may be rejected; pagination or a separately designed
bounded download endpoint is future work. No truncation is performed.

This protects the BFF while reading backend JSON; FastAPI may already have
allocated the serialized response and fetch may have buffered a chunk.
It is not an API-wide server-side allocation limit, OIDC token/JWKS
transport limit, decompressor sandbox, hard heap ceiling or CPU timeout.
The backend must not negotiate compression for this internal hop. The
existing AbortSignal deadline applies to fetch and its response stream,
not synchronous JSON.parse. Ingress and direct API callers still require
their own resource limits.

Deterministic tests cover exact boundaries, split Unicode, oversized
streams with absent or misleading lengths, header rejection, invalid
UTF-8/JSON, excessive chunks, cancellation, generic 502 and DELETE 204.
Ordinary CI and normal synthetic Chromium acceptance are required.
Secure third-party logging, credential-safe traceback handling, measured
load tests and direct FastAPI response limits remain separate work.
