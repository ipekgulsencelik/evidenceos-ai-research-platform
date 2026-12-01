# Offline backup alert lifecycle, deduplication and escalation

**Status: synthetic/offline state machine, NOT a production monitoring
service, pager, scheduler, authenticated evidence adapter or permission to
release.** This is a contract for future operations infrastructure.

The existing [alarm-decision contract](backup-recovery-alert-decision.md)
maps untrusted backup/WAL/restore claims to minimal static reason codes.
This milestone adds a deterministic state transition function to suppress
duplicate notifications and identify a long-running incident. It does not
send an actual notification and it does not persist state.

## Input and output

From the repository root, supply an approved backup *declaration*,
independently collected *observation* and optionally the **previous
non-secret state** from a trusted durable monitor:

```powershell
python scripts/backup_alert_lifecycle.py <policy.json> <evidence.json> [previous-state.json]
```

The first run omits the state file. **The command reads but never creates
or overwrites one.** The output JSON includes:

- `event=evidenceos.backup.alert.lifecycle`
- `action` (fixed enum below)
- `release_decision=block_release` for **every outcome**, including
  internally consistent self-reported claims
- `assurance=self_reported_untrusted`
- fixed `severity`, `families`, `reason_codes`
- `state`: next state, containing only a phase, the server-supplied UTC
  check/incident timestamps, a SHA-256 digest of bounded reason codes,
  and an escalation flag; no project IDs, hosts, accounts or credentials

### Transitions

| Previous phase | Observation | Action | Next phase |
| --- | --- | --- | --- |
| no state / normal | inconsistent | `raise` | firing |
| no state / normal | internally consistent | `no_alert` | normal |
| firing | same failure signature, short interval | `suppress` | firing |
| firing | different reason codes | `update` | firing |
| firing | same failure for at least **30 minutes** | `escalate` once | firing |
| firing | same failure at least **60 minutes** after last emitted action | `remind` | firing |
| firing | internally consistent, but **unattested** | `recovery_candidate` | recovery_candidate |
| recovery_candidate | still internally consistent | `hold_recovery` | recovery_candidate |
| recovery_candidate | new failure | `reopen` | firing |

The 30/60-minute intervals are **illustrative contract defaults** in
the pure function, not approved on-call service-level objectives. The
future operator must select and record a real alert policy. A different
failure within the same family is NOT suppressed if its reason-code
digest changes. No state transitions ever authorize release.

`recovery_candidate` is a deliberate safeguard. An unauthenticated
report that an archive or WAL gap is fixed must **not** automatically
clear a critical incident; a future independently authenticated monitor
must verify the storage, keys, backup catalog and restore status before
it is allowed to resolve a real incident.

### Failure modes

- The previous state must contain exactly the permitted fields and a
  valid UTC chronology. Unknown fields, secret-like additions, malformed
  digests, timestamps in the future and states older than **seven days**
  are rejected. Nothing from invalid input is echoed into diagnostic logs.
- The CLI never persists or mutates evidence, state, databases or cloud
  credentials. An operator-owned persistent state store must use
  concurrency control/atomic compare-and-swap; otherwise parallel workers
  can emit duplicate alerts.
- All CLI evaluations intentionally return a **nonzero status**:
  `1` for a valid lifecycle result because production release is
  always blocked with unattested data, and `2` for invalid input.
  Consumers **must not** treat an exit code of 1 as a failed script
  delivery or a signal to retry endlessly. They should parse the fixed
  `action` field only after successful validation.
- A forged or replayed **well-formed** prior state can still cause
  suppression: the format validator does NOT authenticate state.
  A future state store must provide access controls, integrity protection,
  replay prevention and transaction coordination.
- A future notifier must route actions through approved escalation
  policies, deduplication keys and delivery acknowledgments. A
  `suppress` action suppresses a *candidate message*, not the actual
  backup safety condition or release gate. Missing evidence never
  silently clears prior failures.

## CI contract

```powershell
python -m unittest discover -s scripts -p "test_backup_alert_lifecycle.py" -v
```

Tests cover first alarm, duplicate suppression, escalation, repeated
reminders, changed failure fingerprint, **unattested recovery holds**,
reopening, timestamp/replay/unknown-field rejection and secret-free
diagnostics. The committed production-like examples are intentionally
incomplete and **must fail closed**.

This work is a bridge to **real** monitoring, not a replacement for it.
The current backlog in [Issue #38](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/issues/38)
still requires an approved cloud provider, KMS, immutable off-host
PostgreSQL backups, a read-only authenticated evidence adapter, a
durable monitor and notification service, and a fully measured
production-like recovery exercise.
