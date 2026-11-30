"""Emit a deterministic, minimal backup alert-decision record.

Provider-neutral, OFFLINE-ONLY: evaluates claims supplied as JSON and emits
static alarm categories for a future trusted monitor to route. No network,
scheduler, notifications, credentials, or production privileges are included.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from typing import Any

from backup_recovery_evidence import _load_json, evaluate_evidence

ALERT_FAMILIES: dict[str, str] = {
    "backup": "backup_integrity",
    "wal": "wal_archiving",
    "recovery": "recovery_point",
    "restore": "recovery_drill",
    "evidence": "observation_integrity",
    "policy": "policy_configuration",
    "clock": "clock_integrity",
}
SEVERITY: dict[str, str] = {
    "backup_integrity": "critical",
    "wal_archiving": "critical",
    "recovery_point": "critical",
    "recovery_drill": "warning",
    "observation_integrity": "critical",
    "policy_configuration": "critical",
    "clock_integrity": "critical",
    "unclassified": "critical",
}
TOP_LEVEL = {
    "schema_version",
    "event",
    "decision",
    "assurance",
    "severity",
    "families",
    "reason_codes",
}


def decision_record(policy: object, evidence: object, *, now: datetime) -> dict[str, Any]:
    """Return an output containing only fixed messages and evaluator codes.

    The result is NOT an authenticated attestation, monitoring alert, or
    assurance that a real backup exists, even when no inconsistencies exist.
    No input values are forwarded to the decision record.
    """
    reasons = evaluate_evidence(policy, evidence, now=now)
    families = sorted(
        {
            ALERT_FAMILIES.get(reason.split(".", 1)[0], "unclassified")
            for reason in reasons
        }
    )
    severity = (
        "critical"
        if any(SEVERITY[family] == "critical" for family in families)
        else "warning"
        if families
        else "none"
    )
    result: dict[str, Any] = {
        "schema_version": 1,
        "event": "evidenceos.backup.recovery.decision",
        "decision": "block_release" if reasons else "consistent_unattested",
        "assurance": "self_reported_untrusted",
        "severity": severity,
        "families": families,
        "reason_codes": sorted(set(reasons)),
    }
    # Avoid letting future changes accidentally leak arbitrary input fields.
    assert set(result) == TOP_LEVEL
    return result


def main() -> int:
    if len(sys.argv) != 3:
        print(
            "Usage: python scripts/backup_recovery_alert_decision.py <policy.json> <evidence.json>",
            file=sys.stderr,
        )
        return 2

    try:
        policy = _load_json(sys.argv[1])
        evidence = _load_json(sys.argv[2])
    except (OSError, ValueError, UnicodeError):
        # Never echo supplied paths or contents, which may be sensitive.
        print("Unable to read valid, bounded policy/evidence input.", file=sys.stderr)
        return 2

    result = decision_record(policy, evidence, now=datetime.now(timezone.utc))
    print(json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=True))
    return 1 if result["decision"] == "block_release" else 0


if __name__ == "__main__":
    raise SystemExit(main())
