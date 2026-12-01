# Disposable localhost HTTP acceptance harness for signed backup alerts

**Scope: synthetic acceptance testing only. This is NOT a deployed
notification endpoint or a production HTTPS receiver.** The harness
exercises a real HTTP socket over the IPv4 loopback interface in tests
while reusing the [offline signed inbox](backup-alert-signed-receiver.md).
It makes no outbound calls and never handles real research records.

`scripts/backup_alert_loopback_http.py` exposes just
`create_loopback_webhook_server(receiver, confirmation=...)`.
There is **no CLI, auto-start, environment enable flag, configurable
bind host or fixed port**. It refuses creation without the exact
confirmation `isolated-loopback-http-test-only`. When explicitly
created, it binds solely to `127.0.0.1` on an ephemeral port, and
the caller owns starting, stopping and closing the server.

## Request boundary

The reference handler permits only:

- `POST /api/v1/backup-alerts`, with exact
  `Host: 127.0.0.1:<ephemeral-port>`,
  `Content-Type: application/json`, valid single
  `Content-Length` and unique
  `X-EvidenceOS-Signature` /
  `X-EvidenceOS-Idempotency-Key` headers.
- At most **4 KiB** request body and **16 HTTP header fields**,
  an **8 KiB aggregate parsed header budget**, and **1 KiB maximum value**
  per header. Printable ASCII header values and short token-like field names
  are required. These bounds are enforced after Python stdlib header
  parsing: they do **not** turn this into a hardened internet-facing server.
  Chunked transfer, `Expect: 100-continue`, HTTP/1.0, proxy-routing
  overrides (`Forwarded`, `X-Forwarded-Host`, `X-Original-URL`,
  `X-Rewrite-URL`) and WebSocket upgrades are rejected.
  Unsupported conventional methods (including TRACE and CONNECT) return
  405; no alternate request path can reach the receiver.
- The existing inbox verifies a matching HMAC-SHA256 request signature,
  allowlisted alarm candidate, stable event ID and SQLite replay
  protection; first and repeated requests remain `202 pending`.
  Same-ID different signed bytes are rejected with `409`.
- A separately verified, proof-gated event can return an HMAC-signed
  `200 delivered` receipt, accepted by the existing HTTPS sender
  contract. **Default `DenyAllProofVerifier` never issues it.**

The handler returns short, body-free failure responses, disables
inherited request logging (which may include untrusted path/query
contents), sets `Cache-Control: no-store` and
`X-Content-Type-Options: nosniff`, closes connections after each
request and enforces a 2-second socket timeout for unresponsive local
clients. Unrecognized HTTP methods are not part of the contract.

## CI validation

```powershell
python -m unittest discover -s scripts -p "test_backup_alert_loopback_http.py" -v
python -m unittest discover -s scripts -p "test_backup_alert_loopback_hardening.py" -v
```

The tests create disposable SQLite databases and ephemeral loopback HTTP
servers, issue **actual local HTTP requests** with positive/negative
headers, exact payloads, signatures, body limits and changed-ID
replays. Additional adversarial tests exercise duplicate Host and
Content-Length headers, cumulative header limits, partial-body EOF,
single-request-per-connection behavior under attempted pipelining,
unsupported methods, HTTP/1.0 and proxy-routing headers. One test adapts the existing strictly HTTPS sender through a
**synthetic bridge** that routes its request to `127.0.0.1` HTTP.
This does **not** disable or relax the production sender's TLS
requirements, and it makes no external network request. The proof
verifier used in the successful receipt test is explicitly synthetic.

## Why this is not production-ready

Local HTTP does not provide TLS in transit; it may only be used for
temporary localhost acceptance tests and **must not** be exposed on
`0.0.0.0`, an external host, a Kubernetes Service or the public
internet. This stdlib server is single-threaded and has no
distributed rate limiting, high availability, auth gateway,
production key rotation, independent observability, managed queue,
provider-delivery proof or security review.

The live receiver, scheduled monitoring, immutable offsite
PostgreSQL backups, KMS, trusted backup/WAL evidence and verified
production-like RPO/RTO are still open in
[Issue #38](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/issues/38).
Passing these loopback tests cannot authorize a release.
