"""Offline staging provider-decision preflight; never touches cloud accounts.

Checks whether a proposed managed PostgreSQL backup architecture has all
required planning fields and matches an independently valid backup policy.
Passing means *declarations are internally consistent*, NOT production
approval, cost validation, service provisioning or operational assurance.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

from backup_policy_contract import IDENTIFIER, PLACEHOLDER_PREFIXES, validate_policy
from backup_recovery_evidence import _load_json

STACKS: dict[str, dict[str, str]] = {
    "aws": {
        "postgres": "rds-postgresql",
        "backup": "rds-automated-backups-and-aws-backup",
        "immutable_copy": "aws-backup-locked-vault",
        "keys": "aws-kms",
        "observability": "amazon-cloudwatch",
    },
    "gcp": {
        "postgres": "cloud-sql-postgresql",
        "backup": "cloud-sql-pitr-and-enhanced-backups",
        "immutable_copy": "backup-dr-locked-vault",
        "keys": "cloud-kms",
        "observability": "cloud-monitoring",
    },
    "azure": {
        "postgres": "azure-postgresql-flexible-server",
        "backup": "flexible-server-pitr-and-azure-backup",
        "immutable_copy": "azure-backup-immutable-vault",
        "keys": "azure-key-vault",
        "observability": "azure-monitor",
    },
}
_TOP = {
    "schema_version", "decision_status", "environment", "provider", "region",
    "services", "owners", "review", "controls",
}
_SERVICES = set(next(iter(STACKS.values())))
_OWNERS = {"platform_owner", "security_reviewer", "data_custodian"}
_REVIEW = {"budget_currency", "monthly_budget_ceiling", "residency_review_ticket",
           "provider_decision_ticket"}
_CONTROLS = {
    "private_postgres_endpoint",
    "separate_backup_failure_domain",
    "immutable_copy_separate_from_pitr",
    "independent_restore_principal",
    "independent_kms_recovery",
    "least_privilege_observer",
    "synthetic_staging_first",
    "separate_restore_target",
    "alert_delivery_acceptance_required",
    "pitr_restore_rehearsal_required",
}
_REGION = re.compile(r"^[a-z][a-z0-9-]{2,35}$")


def _object(value: object, expected: set[str], path: str,
            errors: list[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        errors.append(f"{path}.not_object")
        return {}
    if set(value) - expected:
        errors.append(f"{path}.unknown_fields")
    if expected - set(value):
        errors.append(f"{path}.missing_fields")
    return value


def _role(value: object) -> bool:
    return (
        isinstance(value, str)
        and IDENTIFIER.fullmatch(value) is not None
        and not value.upper().startswith(PLACEHOLDER_PREFIXES)
    )


def validate_provider_decision(policy: object, plan: object) -> list[str]:
    """Pure, static-code-only errors; never reflect input keys or secrets."""
    if validate_policy(policy):
        return ["policy.invalid"]
    assert isinstance(policy, dict)
    errors: list[str] = []
    selected = _object(plan, _TOP, "plan", errors)
    if type(selected.get("schema_version")) is not int or selected["schema_version"] != 1:
        errors.append("plan.schema_version")
    if selected.get("decision_status") != "draft":
        errors.append("plan.decision_status")
    if selected.get("environment") != "staging" or selected.get("environment") != policy["environment"]:
        errors.append("plan.environment")
    provider = selected.get("provider")
    if not isinstance(provider, str) or provider not in STACKS:
        errors.append("plan.provider")
    region = selected.get("region")
    if not isinstance(region, str) or _REGION.fullmatch(region) is None or region.upper().startswith(PLACEHOLDER_PREFIXES):
        errors.append("plan.region")

    services = _object(selected.get("services"), _SERVICES, "plan.services", errors)
    if isinstance(provider, str) and provider in STACKS:
        for name, expected in STACKS[provider].items():
            if services.get(name) != expected:
                errors.append(f"plan.services.{name}")
    else:
        # Values must be literals from a reviewed candidate stack.
        for name in _SERVICES:
            if services.get(name) not in {value[name] for value in STACKS.values()}:
                errors.append(f"plan.services.{name}")
    owners = _object(selected.get("owners"), _OWNERS, "plan.owners", errors)
    for key in _OWNERS:
        if not _role(owners.get(key)):
            errors.append(f"plan.owners.{key}")
    if all(_role(owners.get(k)) for k in _OWNERS) and len({owners[k] for k in _OWNERS}) < 2:
        errors.append("plan.owners.separation_of_duties")

    review = _object(selected.get("review"), _REVIEW, "plan.review", errors)
    if review.get("budget_currency") not in ("USD", "EUR", "TRY"):
        errors.append("plan.review.budget_currency")
    cap = review.get("monthly_budget_ceiling")
    if type(cap) is not int or cap <= 0:
        errors.append("plan.review.monthly_budget_ceiling")
    for ticket in ("residency_review_ticket", "provider_decision_ticket"):
        if not _role(review.get(ticket)):
            errors.append(f"plan.review.{ticket}")
    controls = _object(selected.get("controls"), _CONTROLS, "plan.controls", errors)
    for key in _CONTROLS:
        if controls.get(key) is not True:
            errors.append(f"plan.controls.{key}")

    # This is an offline *proposal* checker. Every result, including
    # success, is permanently forbidden from authorizing cloud actions.
    return sorted(set(errors))


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: python scripts/backup_provider_preflight.py <policy.json> <plan.json>", file=sys.stderr)
        return 2
    try:
        policy, plan = _load_json(sys.argv[1]), _load_json(sys.argv[2])
    except (OSError, ValueError, UnicodeError):
        print("Invalid or oversized JSON input; no deployment authorized.", file=sys.stderr)
        return 2
    errors = validate_provider_decision(policy, plan)
    if errors:
        print(json.dumps({
            "schema_version": 1,
            "status": "incomplete",
            "deployment_authorized": False,
            "errors": errors,
        }, sort_keys=True))
        return 1
    print(json.dumps({
        "schema_version": 1,
        "status": "declaration_consistent_unattested",
        "deployment_authorized": False,
        "errors": [],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
