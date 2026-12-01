# Opt-in signed HTTPS webhook transport (not deployed)

**Status:** implemented code with synthetic test coverage. There is
**no configured real webhook URL, notification account, secret, scheduler
or production alert delivery** in EvidenceOS. Merely merging this
transport cannot generate an external message.

`scripts/backup_alert_https_webhook.py` implements
`HttpsSignedWebhookTransport`, compatible with the existing
`AlertDeliveryWorker` transport protocol. By default
`enabled=False`: calling `submit` makes **no network request** and
returns `provider_unavailable`. There is no app runtime wiring or
automatic background task.

## Explicit staging-only activation contract

Activation is deliberately an operation, not a default:

- Operators must supply an **exact**, independently reviewed HTTPS URL
  and a matching lowercase DNS hostname. No wildcard, HTTP, embedded
  credentials, query, fragment, non-443 port, IP literal, localhost or
  alternate domain is accepted. Redirects are never followed.
- A randomly generated signing secret of at least 32 bytes must come
  from a protected secret manager. Never commit it, put it in a URL,
  pass it as a command-line flag or include it in logs.
- Python's default certificate chain and hostname verification apply.
  The HTTP client ignores environment proxies to avoid accidental
  credential forwarding. A bounded (default 5-second, max 10-second)
  timeout and 4 KiB outbound / 1 KiB inbound size limits apply.
- **Network egress policy remains mandatory.** URL hostname checks do
  not prevent DNS rebinding, and no runtime egress firewall, DNS pinning,
  private-address block or cloud-network isolation is installed here.
  Production use must be reviewed against SSRF, permitted destinations,
  provider authentication and incident response before any enablement.

## Signed request and signed receipt

The body contains only the previously validated, fixed-field alarm
candidate, schema version and the stable 32-hex `idempotency_key`:

```json
{
  "schema_version": 1,
  "idempotency_key": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "candidate": {
    "event": "evidenceos.backup.alert.notification_candidate",
    "action": "raise",
    "release_decision": "block_release",
    "assurance": "self_reported_untrusted",
    "severity": "critical",
    "families": ["wal_archiving"],
    "reason_codes": ["wal.archive_gap_exceeded"]
  }
}
```

The sender signs the exact compact request bytes with HMAC-SHA256,
prefixing the bytes with `evidenceos.webhook.request.v1\n`.
The `X-EvidenceOS-Signature` header contains `sha256=<hex>`.
The receiver must verify the signature in constant time and reject
replay or unauthorized clients. A stable
`X-EvidenceOS-Idempotency-Key` supports downstream deduplication.

**An ordinary HTTP 200/201/202 response is not confirmation.** To
acknowledge the local outbox, the receiver must:

1. Return HTTP **200** with a JSON body containing exactly
   `{"status":"delivered","idempotency_key":"<same-hex-id>"}`.
2. Sign those exact response bytes using the separate HMAC context
   `evidenceos.webhook.receipt.v1\n`.
3. Supply `X-EvidenceOS-Receipt: sha256=<hex>`.

The transport rejects an absent/bad signature, duplicate/unknown JSON
keys, a mismatched ID, an oversized response, 202 without receipt,
unexpected status, and HTTP redirects. For allowable failure classes,
429 maps to `rate_limited`, 408/425/5xx to
`provider_unavailable`, and selected other 4xx to `permanent`.
No raw provider errors or content are written to the outbox.
A signed `delivered` result asserts only that the **reviewed
receiver claims delivery**, not that an operator read the notification.

## Remaining gaps

- There is **no production webhook receiver** with this exact custom
  receipt protocol. Do not assume Slack, Teams, PagerDuty or generic
  webhook endpoints implement it. A provider-specific adapter and
  acceptance tests would be required.
- No deployed outbound egress ACL, DNS rebinding protection,
  certificate/secret rotation automation, key custody, receiver replay
  defense, rate limiting, external notifier configuration, scheduled
  monitor, alert escalation or provider-backed backup evidence exists.
- HMAC requests and receipts do not prove the underlying backup
  observations are true. The earlier self-reported recovery checks
  continue to enforce `release_decision=block_release`.
- A receiver may deliver externally but the worker may lose its lease
  before acknowledgment. Real delivery is **at least once**, and
  receiver-side idempotency plus audit of receipts are mandatory.

## Safe validation

The CI tests inject a fake HTTPS sender, with **no actual network**.
They verify default-off behavior, URL/secret validation, request HMAC,
receipt HMAC, redirect handling, error classifications, secret-field
rejection, and integration with a disposable SQLite outbox and
the single-cycle delivery worker.

```powershell
python -m unittest discover -s scripts -p "test_backup_alert_https_webhook.py" -v
```

This milestone enables a later provider/receiver integration design,
**not production deployment or notifications**. Issue #38 remains open
for a selected provider, immutable encrypted backup/KMS, provider-
authenticated catalog/WAL receipts, real scheduled monitoring, actual
notification delivery and independently measured recovery RPO/RTO.
