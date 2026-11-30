# Recovery alarm decision contract (offline)

**Status: code-level operational readiness foundation, not production
monitoring.** This milestone converts the previous backup evidence
consistency checks into **structured, privacy-minimized alarm decisions**
that a future, authenticated, separately provisioned monitoring system
can interpret. It does **not** run on a schedule, authenticate to a cloud
backup catalog, deliver notifications or grant production release.

## Existing inputs

The two inputs are exactly the same as the previous offline validator:
a separately reviewed policy file and provider-derived backup observation,
both using the established JSON schemas and no credentials or research data.

```powershell
python scripts/backup_recovery_alert_decision.py path/to/private/policy.json path/to/private/observation.json
```

The committed example documents are intentionally incomplete and must
always trigger a nonzero exit status. Never write real provider keys,
database URLs, access tokens, emails or patient/research content into
these files or repository CI.

## Fixed, machine-readable result

The program emits **one JSON line** containing exactly these keys:

```json
{
  "schema_version": 1,
  "event": "evidenceos.backup.recovery.decision",
  "decision": "block_release",
  "assurance": "self_reported_untrusted",
  "severity": "critical",
  "families": ["wal_archiving"],
  "reason_codes": ["wal.archive_gap_exceeded"]
}
```

- Exit `0`: `consistent_unattested` (internally consistent declarations,
  **not proof of a real backup or a go-live authorization**).
- Exit `1`: `block_release` (one or more integrity, freshness or rehearsal
  checks failed). No release or production traffic promotion is permitted.
- Exit `2`: input could not be safely loaded. This is also an operational
  failure and **must be treated as an alarm**, not as success.

Alarm family mapping uses fixed, bounded values:

| Family | Severity | Trigger examples |
| --- | --- | --- |
| `backup_integrity` | critical | Unverified encrypted/immutable archive or stale backup |
| `wal_archiving` | critical | Missing WAL continuity or archive gap |
| `recovery_point` | critical | Recoverable point older than declared RPO |
| `observation_integrity` | critical | Old, missing, future or malformed observation |
| `policy_configuration` | critical | Incomplete, insecure or inconsistent policy |
| `clock_integrity` | critical | Missing UTC clock assumptions |
| `recovery_drill` | warning | Failed, stale or too-slow isolated rehearsal |

Any failed check blocks release, even if its family is warning. A mixture
of warning and critical failures is critical. An unknown code maps to
`unclassified` and is critical. The output includes **only predefined
reason codes**; it never copies timestamps, project IDs, URLs, file names,
unexpected JSON keys, credentials, research material or input values.
Outputs must still be access-controlled and retained under an approved
operations logging policy.

## Critical limits

- A manually edited observation file can lie. A zero exit code **does
  not** mean backups have been verified in a real provider.
- This tool **does not send alerts** to email, Slack, PagerDuty or any
  external provider and does not provide a scheduling service. The future
  monitor must take the exit status + structured record and deliver
  appropriately authenticated, deduplicated and tested notifications.
- If a future monitor cannot obtain a provider-authenticated observation,
  it must **fail closed**, never fabricate success-shaped JSON.
- Backup/recovery alarms must be tested with fake/synthetic data first,
  including missed observations, deleted archives, invalid grants,
  WAL gaps, restore failures, provider outages and monitoring delivery
  failures. Maintain auditable escalation and on-call ownership.
- A future adapter should verify source authenticity, provenance and
  inventory consistency before constructing an observation.

## Next integration gates

1. Select a supported, managed PostgreSQL backup provider, off-host
   immutable storage and independently recoverable key manager.
2. Select actual recovery objectives, alert escalation owner, retained
   audit evidence and monitoring platform.
3. Implement a **read-only, least-privilege adapter** that fetches
   authenticated backup and WAL status and independent restore-job
   receipts. No direct access from public API traffic.
4. Schedule a protected internal monitor, enforce sample deadlines,
   deduplicate alerts and test both raised and resolved notifications.
5. Run a separate-target production-like recovery drill, record
   *end-to-end* incident RTO and actual recoverable-point RPO, then seek
   human release approval.

The previous [evidence gate](backup-recovery-evidence-gate.md) and
[architecture proposal](backup-architecture-proposal.md) describe the
remaining prerequisites. Issue #38 stays open until those real operations
are demonstrated.
