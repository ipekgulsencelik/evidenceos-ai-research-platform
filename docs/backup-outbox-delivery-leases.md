# Offline SQLite outbox delivery leases (reference, no notifications)

**Not a production notifier.** This local synthetic reference extends the
[atomic SQLite alert journal](backup-alert-atomic-outbox.md) with exclusive
delivery claims, bounded retries and dead-letter status for notification
*candidates*. It does not send emails, webhooks, SMS, pager alerts or
messages; it cannot verify provider-authenticated backup evidence and
never authorizes a release. The database is caller-owned and separate
from the EvidenceOS application and customer research data.

## Delivery contract

The `scripts/backup_alert_delivery.py` module implements
`SQLiteOutboxDelivery(connection)`, requiring a dedicated SQLite
connection in autocommit mode (`isolation_level=None`).

- `claim(now=UTC_datetime)` selects the oldest eligible unacknowledged
  candidate inside `BEGIN IMMEDIATE`, creates an opaque lease token,
  increments the attempt number and returns the existing, validated
  candidate plus an **unchanged event ID** for downstream idempotency.
  Concurrent local processes cannot claim the same unexpired message.
- `delivered(event_id, lease_token, now=...)` may mark a candidate
  acknowledged **only after an external caller independently confirms
  delivery**. The token must match the current unexpired lease. An
  expired or superseded token cannot acknowledge a message.
- `failed(event_id, lease_token, now=..., reason=...)` accepts only the
  fixed error codes `transient`, `rate_limited`,
  `provider_unavailable`, or `permanent`. Transient failures
  schedule bounded exponential retry delays; permanent failures and
  exhausted attempts become **dead-letter** states.
- `counts()` reports aggregate `leased`, `retry`, `dead`, and
  `delivered` counts without exposing payloads or destinations.
  Dead-letter candidates stay unacknowledged for independent human
  review; no automatic dead-letter deletion occurs.
- If a worker crashes while holding a lease, a later worker may
  reclaim the same stable event ID after lease expiry, until
  `max_attempts` is exhausted. The attempt counter and lease state
  survive the SQLite connection closing and reopening.

Default **synthetic** parameters are three total attempts, a 60-second
lease and 30-second base backoff; these are not production SLAs.
Exponential backoff is capped at one hour. Final expired leases are
marked dead on the next claim evaluation.

## Failure and security boundaries

1. **No actual message delivery.** A future notifier must use the
   unmodified `idempotency_key` with a provider that supports reliable
   deduplication; otherwise a crash between actual send and local
   acknowledgment can generate a duplicate external message.
2. The old `SQLiteAlertJournal.pending()` and `acknowledge()` are
   low-level local helpers **without lease fencing**. Do not use
   their acknowledgment method in a future multi-worker delivery path;
   use `SQLiteOutboxDelivery.delivered` after receipt confirmation.
3. SQLite is a single-file local demonstration, **not a distributed
   highly available datastore**. No database encryption, hardened
   storage permissions, production backup retention, managed key
   handling or audit attestations are installed. Do not mount the
   database over a shared network filesystem.
4. No scheduler, real provider adapter, network calls, webhook
   destination, service account or external notification is created.
   This module performs only local SQLite operations on its caller-
   supplied connection.
5. Busy, malformed, stale-lease and corrupt-record conditions must be
   treated as failed operations; the caller must independently alert
   if the whole monitor or SQLite storage becomes unavailable.
6. The backing candidate payload only contains fixed, bounded alarm
   categories. Untrusted input values, URLs, credentials, personal
   details, research material and free-form exception messages must
   not enter the outbox. Failure reasons are allowlisted static codes.
7. Every downstream notification or restore still requires trusted
   observations from a selected, least-privilege backup provider.
   `recovery_candidate` is not a verified resolution and cannot
   authorize a production release.

## Test

Run from the repository root:

```powershell
python -m unittest discover -s scripts -p "test_backup_alert_delivery.py" -v
```

The CI gate uses only synthetic temporary SQLite databases and exercises
competing workers, restarts, expired and superseded leases, permanent
failures, bounded retries, dead-letter transitions, corrupt payloads,
and secrets exclusion. No production PostgreSQL/Keycloak/Redis resources
or external accounts are touched.

**Issue #38 stays open** until approved immutable encrypted off-site
PostgreSQL backup/KMS, provider-authenticated catalog and WAL receipts,
a real durable monitor with notification delivery and escalation, and a
representative independent recovery exercise with measured RPO/RTO
are all deployed and independently approved.
