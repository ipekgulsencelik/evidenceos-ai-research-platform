"""Offline backup-alarm lifecycle and deduplication contract.

Consumes the preceding fail-closed decision, plus a caller-persisted,
non-secret state. No scheduler, network, disk writes, notification transport
or release authorization. Never trusts a self-reported recovery as cleared.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

from backup_recovery_alert_decision import decision_record
from backup_recovery_evidence import _load_json

_STATE_FIELDS = {
    "schema_version",
    "phase",
    "first_detected_at",
    "last_checked_at",
    "last_emitted_at",
    "incident_fingerprint",
    "escalated",
}
_PHASES = {"normal", "firing", "recovery_candidate"}
_HEX = re.compile(r"^[0-9a-f]{64}$")
_TIMESTAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
MAX_STATE_AGE = timedelta(days=7)
DEFAULT_ESCALATE_AFTER = timedelta(minutes=30)
DEFAULT_REMIND_AFTER = timedelta(minutes=60)


def _utc(value: object) -> datetime:
    if not isinstance(value, str) or not _TIMESTAMP.fullmatch(value):
        raise ValueError("Invalid lifecycle state timestamp")
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError as exc:
        raise ValueError("Invalid lifecycle state timestamp") from exc


def _stamp(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def validate_prior_state(value: object, *, now: datetime) -> dict[str, Any] | None:
    """Reject malformed, future, secret-bearing or replayed state.

    Errors are deliberately static and do not contain any input keys/values.
    """
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != _STATE_FIELDS:
        raise ValueError("Invalid lifecycle state shape")
    if type(value["schema_version"]) is not int or value["schema_version"] != 1:
        raise ValueError("Invalid lifecycle state version")
    phase = value["phase"]
    if not isinstance(phase, str) or phase not in _PHASES:
        raise ValueError("Invalid lifecycle state phase")
    if type(value["escalated"]) is not bool:
        raise ValueError("Invalid lifecycle state escalation flag")
    last_checked = _utc(value["last_checked_at"])
    if last_checked > now or now - last_checked > MAX_STATE_AGE:
        raise ValueError("Stale or future lifecycle state")
    first = value["first_detected_at"]
    emitted = value["last_emitted_at"]
    fingerprint = value["incident_fingerprint"]
    if phase == "normal":
        if any(part is not None for part in (first, emitted, fingerprint)):
            raise ValueError("Invalid normal lifecycle state")
        if value["escalated"]:
            raise ValueError("Invalid normal lifecycle escalation")
    else:
        first_at, emitted_at = _utc(first), _utc(emitted)
        if not (first_at <= emitted_at <= last_checked):
            raise ValueError("Out-of-order lifecycle state")
        if not isinstance(fingerprint, str) or _HEX.fullmatch(fingerprint) is None:
            raise ValueError("Invalid lifecycle fingerprint")
    return value


def advance_lifecycle(
    policy: object,
    evidence: object,
    previous: object,
    *,
    now: datetime,
    escalate_after: timedelta = DEFAULT_ESCALATE_AFTER,
    remind_after: timedelta = DEFAULT_REMIND_AFTER,
) -> dict[str, Any]:
    """Return a deterministic lifecycle event and next (untrusted) state.

    Successful self-reported evidence is only a *candidate* for recovery.
    No result from this method authorizes a production release.
    """
    if (
        now.tzinfo is None
        or now.utcoffset() != timedelta(0)
        or now.microsecond
        or escalate_after <= timedelta()
        or remind_after <= timedelta()
    ):
        raise ValueError("Invalid lifecycle evaluation clock or thresholds")
    old = validate_prior_state(previous, now=now)
    decision = decision_record(policy, evidence, now=now)
    failing = decision["decision"] == "block_release"
    timestamp = _stamp(now)
    fingerprint = (
        hashlib.sha256(
            json.dumps(decision["reason_codes"], separators=(",", ":")).encode("ascii")
        ).hexdigest()
        if failing
        else None
    )

    if old is None:
        old_phase = "normal"
    else:
        old_phase = old["phase"]

    if failing:
        if old_phase == "normal":
            action = "raise"
            first = timestamp
            escalated = False
            emitted = timestamp
        elif old_phase == "recovery_candidate":
            action = "reopen"
            first = old["first_detected_at"]
            escalated = old["escalated"]
            emitted = timestamp
        elif fingerprint != old["incident_fingerprint"]:
            action = "update"
            first = old["first_detected_at"]
            escalated = old["escalated"]
            emitted = timestamp
        else:
            first = old["first_detected_at"]
            if not old["escalated"] and now - _utc(first) >= escalate_after:
                action = "escalate"
                escalated = True
                emitted = timestamp
            elif now - _utc(old["last_emitted_at"]) >= remind_after:
                action = "remind"
                escalated = old["escalated"]
                emitted = timestamp
            else:
                action = "suppress"
                escalated = old["escalated"]
                emitted = old["last_emitted_at"]
        state = {
            "schema_version": 1,
            "phase": "firing",
            "first_detected_at": first,
            "last_checked_at": timestamp,
            "last_emitted_at": emitted,
            "incident_fingerprint": fingerprint,
            "escalated": escalated,
        }
    elif old_phase == "normal":
        action = "no_alert"
        state = {
            "schema_version": 1,
            "phase": "normal",
            "first_detected_at": None,
            "last_checked_at": timestamp,
            "last_emitted_at": None,
            "incident_fingerprint": None,
            "escalated": False,
        }
    else:
        action = "recovery_candidate" if old_phase == "firing" else "hold_recovery"
        state = {
            **old,
            "phase": "recovery_candidate",
            "last_checked_at": timestamp,
        }

    return {
        "schema_version": 1,
        "event": "evidenceos.backup.alert.lifecycle",
        "action": action,
        "release_decision": "block_release",
        "assurance": "self_reported_untrusted",
        "severity": decision["severity"],
        "families": decision["families"],
        "reason_codes": decision["reason_codes"],
        "state": state,
    }


def main() -> int:
    if len(sys.argv) not in (3, 4):
        print(
            "Usage: python scripts/backup_alert_lifecycle.py <policy.json> <evidence.json> [prior-state.json]",
            file=sys.stderr,
        )
        return 2
    try:
        policy = _load_json(sys.argv[1])
        evidence = _load_json(sys.argv[2])
        previous = _load_json(sys.argv[3]) if len(sys.argv) == 4 else None
        result = advance_lifecycle(
            policy, evidence, previous, now=datetime.now(timezone.utc).replace(microsecond=0)
        )
    except (OSError, ValueError, UnicodeError):
        print("Lifecycle input invalid: release remains blocked.", file=sys.stderr)
        return 2
    print(json.dumps(result, separators=(",", ":"), sort_keys=True, ensure_ascii=True))
    # A result is NEVER a production release approval. Deliberately return
    # nonzero even if the evidence happens to be internally consistent.
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
