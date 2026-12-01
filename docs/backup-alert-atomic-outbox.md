# Atomic SQLite alert journal and local outbox (reference only)

**Status: local synthetic/staging reference, NOT a production alarm service.**
This milestone persists the output of the [backup alarm lifecycle
state machine](backup-alert-lifecycle.md) in a caller-supplied **dedicated**
SQLite database, and records a potential notification in the same
transaction as the lifecycle update.

No PostgreSQL instance, EvidenceOS application database, Redis service,
Keycloak identity provider, external backup provider, email account or
production environment is accessed by this code. The module does not open
a file by itself, run a scheduler or send notifications.

## Why an atomic journal?

The earlier lifecycle stage is pure and requires the caller to retain
the previous state. A naive monitor could have two workers read the
same state and both enqueue an identical notification, or crash after
changing the state but before recording the notification.

The reference implementation introduces:

- SQLite `BEGIN IMMEDIATE`: serializes independent writers on the same
  file (within SQLite's concurrency model), enabling one worker to
  claim a new alarm while a second worker sees the updated state.
- One `backup_alert_state` singleton record with the previously
  validated, **non-secret** lifecycle state.
- One `backup_alert_outbox` record for each potential notification
  (`raise`, `update`, `escalate`, `remind`, `reopen`, or
  `recovery_candidate`). `suppress`, `hold_recovery` and
  `no_alert` never enqueue.
- Atomic commit of state and candidate notification; if either write
  fails, **both** are rolled back.
- An opaque 32-character hex `idempotency_key` retained across restarts.
  `pending()` only lists queued messages and `acknowledge()` only
  marks a specific ID acknowledged after an *external* caller confirms
  delivery. This code does not send anything and cannot verify delivery.
- Strict allowlists for both persisted state and outbound candidate
  fields. Malformed, secret-bearing or replay-invalid data is rejected
  without echoing unknown values.

## Minimal local use (synthetic data only)

A future *local* test harness can instantiate the journal with a
connection to a private, dedicated temporary SQLite database:

```python
import sqlite3
import sys

# The standalone recovery tools are in the repository's scripts folder.
sys.path.insert(0, "scripts")
from backup_alert_sqlite_journal import SQLiteAlertJournal

# Illustrative only: use a dedicated, synthetic test file.
conn = sqlite3.connect("staging/runtime/backup-alert-test.sqlite", isolation_level=None)
conn.execute("PRAGMA journal_mode=WAL")
journal = SQLiteAlertJournal(conn)

# policy and observation must be synthetic or authenticated by a future
# provider adapter; this module does not fetch either.
# report = journal.evaluate(policy, observation, now=datetime.now(timezone.utc).replace(microsecond=0))
# pending = journal.pending(limit=50)
# journal.acknowledge(pending[0]["idempotency_key"])  # only AFTER confirmed delivery
conn.close()
```

**Do not run this against actual backup credentials or research records.**
The `staging/runtime/` path is already Git-ignored. It must exist and
be access-controlled by the caller; use a secure temporary directory
instead if staging is not configured. This implementation does **not**
provide database encryption at rest, automatic backups, or role-based
access to the journal itself.

To test the reference safely from the repository root:

```powershell
python -m unittest discover -s scripts -p "test_backup_alert_sqlite_journal.py" -v
```

These tests use only separate synthetic temporary SQLite databases and
the existing fixed, synthetic recovery evidence fixtures.

## Delivery and production limitations

A durable outbox is **not** an exactly-once email or pager service:

1. **There is no notifier** and no external delivery attempt or
   acknowledgment. The `acknowledge` method is a primitive for a future
   delivery adapter; it never contacts any service.
2. If a notifier delivers a message but crashes before acknowledgment,
   the same pending ID may be delivered again. A real consumer must
   deduplicate with the stable `idempotency_key`. Loss of the storage
   file loses lifecycle state and pending candidates.
3. SQLite WAL on a local filesystem is **not** a distributed HA store,
   nor a production multi-host lease mechanism. Production needs a
   managed durable backend with transaction isolation, monitoring,
   backups, access control and cryptographic integrity/retention policy.
4. The state and candidate records still rely on **self-reported,
   unauthenticated backup evidence**. No result authorizes release.
   A `recovery_candidate` may be queued for independent review, but
   cannot auto-resolve an incident; `release_decision` remains
   `block_release`.
5. Alarm freshness depends on the future monitor's polling schedule,
   trusted UTC clock, policy selection, provider authentication and
   error handling. A scheduler outage or storage outage must generate
   its own independent alert and prevent release.
6. The production delivery path must enforce approved on-call
   recipients, severity routing, escalation, bounded retries,
   dead-letter handling, rate limits, delivery receipts, explicit
   alert resolution approval and audit retention.

See [backup recovery evidence](backup-recovery-evidence-gate.md),
[alarm decisions](backup-recovery-alert-decision.md), and
[Production readiness](production-readiness.md). Issue #38 remains
open until a real approved provider, immutable encrypted backup
storage, authenticated evidence, reliable alert delivery, and a
production-like independently measured restore are demonstrated.
