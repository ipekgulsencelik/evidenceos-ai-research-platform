"""Fail-closed, offline Terraform saved-plan JSON review for *new* staging.

This is NOT Terraform apply, a cloud policy engine, an authorization grant,
or a proof that backup/KMS controls exist. It reads a saved plan's JSON
representation locally and emits fixed, non-sensitive error identifiers.
Terraform plan JSON may include secrets: do not commit, upload to public CI,
or print it in logs. Only synthetic examples belong in this repository.
"""

from __future__ import annotations

import ipaddress
import json
import sys
from pathlib import Path
from typing import Any

from backup_provider_preflight import validate_provider_decision

_MAX_JSON_BYTES = 2 * 1024 * 1024
_MAX_CHANGES = 128

PROVIDER_RESOURCES: dict[str, dict[str, str]] = {
    "aws": {
        "provider": "registry.terraform.io/hashicorp/aws",
        "database": "aws_db_instance",
        "prefix": "aws_",
    },
    "gcp": {
        "provider": "registry.terraform.io/hashicorp/google",
        "database": "google_sql_database_instance",
        "prefix": "google_",
    },
    "azure": {
        "provider": "registry.terraform.io/hashicorp/azurerm",
        "database": "azurerm_postgresql_flexible_server",
        "prefix": "azurerm_",
    },
}
_PUB_CIDRS = frozenset({"0.0.0.0/0", "::/0"})


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON keys")
        result[key] = value
    return result


def _load_bounded(path: str) -> object:
    with Path(path).open("rb") as stream:
        blob = stream.read(_MAX_JSON_BYTES + 1)
    if len(blob) > _MAX_JSON_BYTES:
        raise ValueError("Plan input exceeds size limit")
    return json.loads(blob.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)


def _public_cidr(value: object, depth: int = 0) -> bool:
    """Flag publicly routable CIDRs in visible values, not only /0."""
    if depth > 20:
        return True
    if isinstance(value, str):
        token = value.strip()
        if token in _PUB_CIDRS:
            return True
        if "/" not in token:
            return False
        try:
            return not ipaddress.ip_network(token, strict=False).is_private
        except ValueError:
            return False
    if isinstance(value, list):
        return any(_public_cidr(item, depth + 1) for item in value)
    if isinstance(value, dict):
        return any(_public_cidr(item, depth + 1) for item in value.values())
    return False


def _marked_sensitive(value: object, depth: int = 0) -> bool:
    """Reject explicitly sensitive leaves, including nested Terraform flags."""
    if depth > 20:
        return True
    if isinstance(value, dict):
        return any(_marked_sensitive(item, depth + 1) for item in value.values())
    if isinstance(value, list):
        return any(_marked_sensitive(item, depth + 1) for item in value)
    if value is None or value is False:
        return False
    return True


def _planned_resources(value: object, errors: list[str]) -> dict[str, tuple[object, object, object]]:
    """Flatten the JSON plan's root and child modules, refusing bad shapes."""
    identities: dict[str, tuple[object, object, object]] = {}

    def walk(module: object, depth: int) -> None:
        if depth > 16 or not isinstance(module, dict):
            errors.append("plan.planned_values.invalid_module")
            return
        items = module.get("resources", [])
        children = module.get("child_modules", [])
        if not isinstance(items, list) or not isinstance(children, list):
            errors.append("plan.planned_values.invalid_module")
            return
        for entry in items:
            if not isinstance(entry, dict):
                errors.append("plan.planned_values.invalid_resource")
                continue
            address = entry.get("address")
            if not isinstance(address, str) or not address or len(address) > 512:
                errors.append("plan.planned_values.invalid_resource")
                continue
            if address in identities:
                errors.append("plan.planned_values.duplicate_address")
            identities[address] = (entry.get("mode"), entry.get("type"), entry.get("provider_name"))
        for child in children:
            walk(child, depth + 1)

    if not isinstance(value, dict) or not isinstance(value.get("root_module"), dict):
        errors.append("plan.planned_values.missing_root")
        return identities
    walk(value["root_module"], 0)
    return identities


def _database_checks(provider: str, after: dict[str, Any],
                     unknown: object) -> list[str]:
    errors: list[str] = []

    def required(field: str, value: object) -> None:
        if after.get(field) is not value:
            errors.append("plan.database." + field)
        if isinstance(unknown, dict) and unknown.get(field):
            errors.append("plan.database.unknown_security_field")

    required("deletion_protection", True)
    if provider in ("aws", "azure"):
        tags = after.get("tags")
        if not isinstance(tags, dict) or tags.get("environment") != "staging":
            errors.append("plan.database.staging_tag")
    if provider == "aws":
        required("publicly_accessible", False)
        required("storage_encrypted", True)
        retention = after.get("backup_retention_period")
        if type(retention) is not int or retention < 7:
            errors.append("plan.database.backup_retention")
        if isinstance(unknown, dict) and unknown.get("backup_retention_period"):
            errors.append("plan.database.unknown_security_field")
    elif provider == "gcp":
        settings = after.get("settings")
        if not isinstance(settings, list) or len(settings) != 1 or not isinstance(settings[0], dict):
            errors.append("plan.database.settings")
        else:
            setting = settings[0]
            labels = setting.get("user_labels")
            if not isinstance(labels, dict) or labels.get("environment") != "staging":
                errors.append("plan.database.staging_tag")
            configuration = setting.get("ip_configuration")
            backup = setting.get("backup_configuration")
            if (not isinstance(configuration, list) or len(configuration) != 1
                    or not isinstance(configuration[0], dict)
                    or configuration[0].get("ipv4_enabled") is not False):
                errors.append("plan.database.private_network")
            if (not isinstance(backup, list) or len(backup) != 1
                    or not isinstance(backup[0], dict)
                    or backup[0].get("enabled") is not True
                    or backup[0].get("point_in_time_recovery_enabled") is not True):
                errors.append("plan.database.pitr")
        if isinstance(unknown, dict) and unknown.get("settings"):
            errors.append("plan.database.unknown_security_field")
    elif provider == "azure":
        required("public_network_access_enabled", False)
        retention = after.get("backup_retention_days")
        if type(retention) is not int or retention < 7:
            errors.append("plan.database.backup_retention")
        if isinstance(unknown, dict) and unknown.get("backup_retention_days"):
            errors.append("plan.database.unknown_security_field")
    return errors


def scan_staging_plan(policy: object, decision: object, tfplan: object) -> list[str]:
    """Review a plan's visible changes; never forward resource addresses/values."""
    if validate_provider_decision(policy, decision):
        return ["decision.incomplete"]
    assert isinstance(decision, dict)
    provider = decision["provider"]
    expected = PROVIDER_RESOURCES[provider]

    if not isinstance(tfplan, dict):
        return ["plan.not_object"]

    errors: list[str] = []
    if tfplan.get("format_version") != "1.2":
        errors.append("plan.format_version")
    if not isinstance(tfplan.get("terraform_version"), str):
        errors.append("plan.terraform_version")
    if tfplan.get("resource_drift", []) != []:
        errors.append("plan.drift_detected")
    if tfplan.get("output_changes", {}) != {}:
        errors.append("plan.output_changes")
    if tfplan.get("deferred_changes", []) != []:
        errors.append("plan.deferred_changes")
    if tfplan.get("errored") is not None:
        errors.append("plan.errored")
    # A first-use staging plan must not carry existing Terraform state.
    # Real state reconciliation needs independent review, not this guard.
    if tfplan.get("prior_state") not in (None, {}):
        errors.append("plan.prior_state_requires_review")
    planned = _planned_resources(tfplan.get("planned_values"), errors)
    changes = tfplan.get("resource_changes")
    if not isinstance(changes, list) or not 1 <= len(changes) <= _MAX_CHANGES:
        errors.append("plan.resource_changes")
        return sorted(set(errors))
    database_count = 0
    changed: dict[str, tuple[object, object, object]] = {}
    for idx, item in enumerate(changes):
        path = f"plan.resource_changes[{idx}]"
        if not isinstance(item, dict):
            errors.append(path + ".not_object")
            continue
        if item.get("mode") != "managed":
            errors.append(path + ".mode")
        kind = item.get("type")
        if not isinstance(kind, str) or not kind.startswith(expected["prefix"]):
            errors.append(path + ".resource_type")
        # A provider prefix is not a safety policy: arbitrary IAM, VPC,
        # security-group and executable resources require separate review.
        if kind != expected["database"]:
            errors.append(path + ".unreviewed_resource_type")
        address = item.get("address")
        if not isinstance(address, str) or not address or len(address) > 512:
            errors.append(path + ".invalid_address")
        else:
            if address in changed:
                errors.append(path + ".duplicate_address")
            changed[address] = (item.get("mode"), kind, item.get("provider_name"))
        if item.get("provider_name") != expected["provider"]:
            errors.append(path + ".provider")
        if item.get("deposed") is not None or item.get("previous_address") is not None:
            errors.append(path + ".replacement")
        change = item.get("change")
        if not isinstance(change, dict):
            errors.append(path + ".change")
            continue
        # This initial-staging scanner is **create-only**. It refuses any
        # existing resource modification, import, replacement or deletion.
        if change.get("actions") != ["create"] or change.get("before", "missing") is not None:
            errors.append(path + ".unsafe_actions")
        if change.get("importing") is not None or change.get("replace_paths"):
            errors.append(path + ".import_or_replace")
        if _marked_sensitive(change.get("after_sensitive", {})):
            errors.append(path + ".sensitive_attributes")
        after = change.get("after")
        unknown = change.get("after_unknown", {})
        if not isinstance(after, dict):
            errors.append(path + ".after")
            continue
        if _public_cidr(after):
            errors.append(path + ".world_open_cidr")
        # Terraform JSON can contain cleartext sensitive material. This
        # scanner will never print such values and refuses obvious
        # credential-bearing input in its visible resource attributes.
        if any(
            isinstance(key, str)
            and any(term in key.lower() for term in ("password", "private_key", "secret_token", "access_key"))
            for key in after
        ):
            errors.append(path + ".credential_fields")
        if unknown is not None and not isinstance(unknown, dict):
            errors.append(path + ".unknown_shape")
            continue
        # Fail closed for any *explicitly public* network setting.
        for key in ("publicly_accessible", "public_network_access_enabled", "ipv4_enabled"):
            if after.get(key) is True:
                errors.append(path + ".public_endpoint")
            if isinstance(unknown, dict) and unknown.get(key):
                errors.append(path + ".unknown_public_endpoint")
        if kind == expected["database"]:
            database_count += 1
            errors.extend(_database_checks(provider, after, unknown))
    if database_count != 1:
        errors.append("plan.managed_postgres_count")
    if planned != changed:
        errors.append("plan.planned_values_mismatch")
    return sorted(set(errors))


def main() -> int:
    if len(sys.argv) != 4:
        print(
            "Usage: python scripts/staging_terraform_plan_guard.py <recovery-policy.json> <provider-decision.json> <terraform-plan.json>",
            file=sys.stderr,
        )
        return 2
    try:
        policy, decision, tfplan = (
            _load_bounded(sys.argv[1]),
            _load_bounded(sys.argv[2]),
            _load_bounded(sys.argv[3]),
        )
        failures = scan_staging_plan(policy, decision, tfplan)
    except (OSError, UnicodeError, ValueError, RecursionError, TypeError):
        print("Unsafe or unreadable JSON input; no infrastructure authorized.", file=sys.stderr)
        return 2
    print(json.dumps({
        "schema_version": 1,
        "status": "unsafe_or_unreviewed" if failures else "synthetic_plan_checks_consistent_unattested",
        "deployment_authorized": False,
        "errors": failures,
    }, sort_keys=True, separators=(",", ":"), ensure_ascii=True))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
