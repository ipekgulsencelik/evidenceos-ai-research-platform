# Opt-in alert delivery worker: synthetic transport contract

**Status: test-only integration boundary, not a production notifier.**
This milestone connects the local SQLite leased outbox from
[delivery leases](backup-outbox-delivery-leases.md) to a **caller-supplied**
transport interface. It does not configure SMTP, webhooks, PagerDuty,
Slack, a cloud backup provider, scheduled jobs or credentials.

The reference module is `scripts/backup_alert_delivery_worker.py`.
Its `AlertDeliveryWorker.run_once()` processes **at most one** outbox
candidate and returns one static outcome (`idle`, `delivered`,
`retry`, `dead` or `stale_lease`). There is no background worker
process and no configured delivery loop.

## Delivery contract

- Each worker claims a candidate via the existing SQLite
  `BEGIN IMMEDIATE` lease. The candidate contains **only bounded
  alarm fields**, not names, research data, endpoints or credentials.
- A transport implementation receives the unchanged stable
  `idempotency_key` and the validated candidate. Transport creation
  and credential handling are intentionally outside this module.
- `TransportResult("confirmed")` means the **trusted adapter asserts
  confirmed delivery**; only this explicit result allows a lease-fenced
  acknowledgment. The caller is responsible for verifying provider
  authentication and the actual delivery receipt. This repository
  contains **no production adapter** that can provide such a receipt.
- `transient`, `rate_limited`, `provider_unavailable` and
  `permanent` outcomes map to the previous bounded retry/dead-letter
  state machine; they are static codes, not copied provider diagnostics.
- Unexpected exceptions or an invalid result type from the injected
  adapter are interpreted as `provider_unavailable` rather than as
  successful delivery. Raw provider error messages are neither printed
  nor stored by the worker.
- `DisabledTransport` is a safe built-in fallback that performs
  **no external I/O** and never confirms a delivery. Tests use
  synthetic in-memory fake transports only.
- The worker gets a caller-injected UTC clock before claiming and after
  attempting delivery. A success arriving **after a lease expires**
  cannot acknowledge that leased event. The original candidate remains
  available for bounded future retry/dead-letter review.

**Delivery remains at-least-once**, not exactly-once: a provider can
actually deliver and then the worker can crash or lose its lease before
local acknowledgment. A future real transport **must** preserve and
enforce the stable event idempotency key across retries.

## Trust and operational boundaries

1. These files **do not send notifications**, and do not create any
   actual recipient, notification transport, schedule, secret or account.
2. An injected adapter can return `confirmed` without real delivery.
   The type contract **is not proof of authenticated provider receipt**.
   Do not wire an untrusted adapter into production.
3. Exceptions from SQLite or the caller's clock remain failures; the
   worker does not hide an unavailable queue or inaccurate time source.
   Independently monitor the monitoring service itself.
4. Even a successful synthetic delivery does **not** resolve an alarm
   or authorize production release. The earlier lifecycle always
   retains `release_decision=block_release` for unattested evidence.
5. A production design still needs a managed HA durable state store,
   independently protected signing/credential access, an authenticated
   backup catalog and WAL inventory, a provider-specific transport,
   bounded concurrency, idempotency enforcement, alert escalation,
   delivery receipt auditing, observability, and incident runbooks.

## Validation

From the repository root:

```powershell
python -m unittest discover -s scripts -p "test_backup_alert_delivery_worker.py" -v
```

CI tests the entirely synthetic happy path, disabled transport, retry
codes, exception sanitization, unexpected transport values, stale
lease, two concurrent claimants and invalid input outcomes. No live
services, production research data or cloud accounts are used.

See [Production readiness](production-readiness.md) and
[Issue #38](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/issues/38)
for the unimplemented external-provider and recovery prerequisites.
