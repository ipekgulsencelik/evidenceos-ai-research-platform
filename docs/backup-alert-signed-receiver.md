# Signed backup webhook receiver contract — isolated reference

**Status: offline, opt-in proof of protocol. Not a deployed receiver, HTTP
endpoint, notification provider, backup monitor or production service.**

This milestone complements the [signed HTTPS sender
adapter](backup-alert-signed-webhook.md) with
`scripts/backup_alert_webhook_receiver.py`. It validates the **exact
request and receipt** format against the same HMAC contexts, using a
caller-supplied disposable SQLite connection. It creates no server,
listener, scheduler, cloud resources, real recipients or credentials.

## Receiving a notification candidate

`SQLiteSignedWebhookReceiver` is **disabled by default**. The caller
must explicitly enable it with a private SQLite connection
(`isolation_level=None`) and a 32-byte or longer HMAC signing secret.
The built-in `DenyAllProofVerifier` refuses every delivery confirmation.

When a signed request is received:

1. Check a maximum 4 KiB body, a valid opaque 32-hex event ID and an
   HMAC-SHA256 request signature using the distinct
   `evidenceos.webhook.request.v1\n` context.
2. Parse JSON with duplicate-field rejection. Demand exactly a schema
   version, ID matching the header and a previously allowlisted
   notification candidate; no research text or arbitrary fields.
3. Under SQLite `BEGIN IMMEDIATE`, insert only
   `event_id`, `SHA256(body)` and the status `pending`.
   The complete request body and secret are **not stored**.
4. Replayed identical signed requests return **202 pending** without
   re-inserting or generating a new event. The same event ID with
   different bytes is a **409 conflict**; it cannot overwrite the first
   candidate.
5. Failed authentication, malformed input and invalid signatures
   never acknowledge a delivery. Database errors fail closed.

There is **no external notification delivery** in this code. In
particular, a valid signed sender request is not evidence that an on-call
operator or an external provider received an alert.

## Proof-gated receipt

The `confirm_delivered(idempotency_key, payload_digest, proof)`
method can move an existing pending event to `delivered` only when an
**independently provided `DeliveryProofVerifier` implementation**
returns exactly `True` for the event, payload hash and proof.

- The built-in verifier **always denies** this transition. No real
  verifier, proof issuer, webhook framework or delivery endpoint is
  configured in the repository.
- Synthetic tests inject a fake proof verifier with fixed test-only
  bytes. This is **not** production authentication or an approved
  delivery receipt.
- A verified event returns HTTP **200** for its original signed
  idempotent request, with exactly
  `{"idempotency_key":"<same-event>","status":"delivered"}`.
  Its body is independently HMAC-SHA256 signed under
  `evidenceos.webhook.receipt.v1\n` and the
  `X-EvidenceOS-Receipt` header.
- The existing sender checks the signature, exact status and event ID
  before acknowledging its lease-fenced local outbox. All pending
  responses remain retryable; the sender cannot treat 202 as success.
- A repeated verified request returns an identical signed receipt. A
  second confirmation is rejected and never creates another delivery.

A real provider integration must **first validate independently
authenticated downstream delivery receipts** and use the reviewed
verifier. A fake verifier or a caller-controlled `proof` is not
appropriate for real notifications.

## E2E CI acceptance (synthetic, zero network)

```powershell
python -m unittest discover -s scripts -p "test_backup_alert_webhook_receiver.py" -v
```

Tests cover default-off, correct and incorrect HMAC, wrong IDs, duplicate
JSON, body bounds, secret-bearing fields, idempotent replay, collision,
SQLite reopen, concurrent requests, default proof denial, invalid
proof, verifier failure rollback, stable signed success receipt and
integration across the existing HTTPS sender and SQLite delivery worker.

The end-to-end synthetic test demonstrates a sender first observing
**202 pending**, leaving its event unacknowledged, followed by a fake
independent proof and a **200 signed receipt**, after which the leased
outbox can acknowledge.

## Production prerequisites (not implemented here)

- Authenticated provider-specific downstream delivery proof, receipt
  audit and a real operator notification route with approved escalation.
- A protected production-grade distributed inbox/outbox, transactional
  delivery handoff, replay controls, retention, secure secret storage,
  signing key rotation, rate limiting and availability alerts.
- A real TLS listener behind ingress and an explicit egress firewall
  with anti-SSRF/DNS-rebinding protections. This isolated reference
  **does not expose a network address**.
- Provider-authenticated backup/WAL evidence, immutable encrypted
  offsite PostgreSQL backups, KMS, restored data checks, and independently
  measured production recovery RPO/RTO and approval.

Issue #38 must remain open until actual operational controls and
independent restore measurements are verified. Passing these mock
protocol tests **does not authorize production release**.
