"""Strict offline review of *declared* staging release-candidate metadata.

No GitHub/registry API calls, signature verification, secrets, approvals,
image publishing, cloud provisioning, release tags or deployment happen here.
A passing declaration is NOT evidence that the stated CI run, SBOM or
human change approvals exist. The result NEVER authorizes deployment.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

_MAX_BYTES = 32768
_SHA = re.compile(r"^[0-9a-f]{40}$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_VERSION = re.compile(r"^v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)-rc\.[1-9][0-9]*$")
_TICKET = re.compile(r"^[A-Za-z][A-Za-z0-9._-]{4,63}$")
_BAD_PREFIXES = ("UNASSIGNED", "UNSELECTED", "TODO", "PLACEHOLDER", "TBD")
_TOP = {
    "schema_version", "environment", "status", "version", "source_commit",
    "ci", "images", "review", "checks",
}
_CI = {"workflow", "run_id", "head_commit", "conclusion"}
_IMAGES = {"api", "web"}
_IMAGE = {"ref", "rollback_ref"}
_REVIEW = {"platform_owner", "security_reviewer", "data_custodian", "change_ticket"}
_CHECKS = {"sbom_review_ticket", "vulnerability_review_ticket",
           "migration_rehearsal_ticket", "rollback_rehearsal_ticket"}
_IMAGE_PREFIX = {
    "api": "ghcr.io/ipekgulsencelik/evidenceos-api@sha256:",
    "web": "ghcr.io/ipekgulsencelik/evidenceos-web@sha256:",
}


def _object(value: object, fields: set[str], label: str, errors: list[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        errors.append(label + ".not_object")
        return {}
    if set(value) - fields:
        errors.append(label + ".unknown_fields")
    if fields - set(value):
        errors.append(label + ".missing_fields")
    return value


def _ticket(value: object) -> bool:
    return (
        isinstance(value, str)
        and _TICKET.fullmatch(value) is not None
        and not value.upper().startswith(_BAD_PREFIXES)
    )


def _immutable_ref(value: object, kind: str) -> bool:
    if not isinstance(value, str) or not value.startswith(_IMAGE_PREFIX[kind]):
        return False
    suffix = value[len(_IMAGE_PREFIX[kind]):]
    return _DIGEST.fullmatch(suffix) is not None


def validate_release_candidate(candidate: object, trusted_source_commit: str) -> list[str]:
    """Only checks static structural agreement with an external expected SHA.

    The expected SHA itself must come from a separately trusted release
    controller or a human-audited checkout; the caller remains responsible.
    """
    if not isinstance(trusted_source_commit, str) or _SHA.fullmatch(trusted_source_commit) is None:
        return ["source.invalid_expected_commit"]

    errors: list[str] = []
    data = _object(candidate, _TOP, "release", errors)
    if type(data.get("schema_version")) is not int or data.get("schema_version") != 1:
        errors.append("release.schema_version")
    if data.get("environment") != "staging" or data.get("status") != "candidate":
        errors.append("release.not_staging_candidate")
    version = data.get("version")
    if not isinstance(version, str) or _VERSION.fullmatch(version) is None:
        errors.append("release.version")
    if data.get("source_commit") != trusted_source_commit:
        errors.append("release.source_mismatch")

    ci = _object(data.get("ci"), _CI, "release.ci", errors)
    if ci.get("workflow") != "CI" or ci.get("conclusion") != "success":
        errors.append("release.ci.unverified_claim")
    if type(ci.get("run_id")) is not int or ci.get("run_id", 0) <= 0:
        errors.append("release.ci.run_id")
    if ci.get("head_commit") != trusted_source_commit:
        errors.append("release.ci.commit_mismatch")

    images = _object(data.get("images"), _IMAGES, "release.images", errors)
    for name in sorted(_IMAGES):
        entry = _object(images.get(name), _IMAGE, f"release.images.{name}", errors)
        current, rollback = entry.get("ref"), entry.get("rollback_ref")
        if not _immutable_ref(current, name):
            errors.append(f"release.images.{name}.immutable_ref")
        if not _immutable_ref(rollback, name):
            errors.append(f"release.images.{name}.immutable_rollback_ref")
        if isinstance(current, str) and current == rollback:
            errors.append(f"release.images.{name}.rollback_not_distinct")

    review = _object(data.get("review"), _REVIEW, "release.review", errors)
    for field in sorted(_REVIEW):
        if not _ticket(review.get(field)):
            errors.append(f"release.review.{field}")
    roles = [review.get(role) for role in ("platform_owner", "security_reviewer", "data_custodian")]
    if all(_ticket(role) for role in roles) and len(set(roles)) != 3:
        errors.append("release.review.separation_of_duties")

    checks = _object(data.get("checks"), _CHECKS, "release.checks", errors)
    for name in sorted(_CHECKS):
        if not _ticket(checks.get(name)):
            errors.append(f"release.checks.{name}")
    return sorted(set(errors))


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def _load(path: str) -> object:
    with Path(path).open("rb") as stream:
        blob = stream.read(_MAX_BYTES + 1)
    if len(blob) > _MAX_BYTES:
        raise ValueError("Oversized release manifest")
    return json.loads(blob.decode("utf-8"), object_pairs_hook=_unique_pairs)


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: python scripts/release_candidate_preflight.py <private-manifest.json> <trusted-source-sha>", file=sys.stderr)
        return 2
    try:
        candidate = _load(sys.argv[1])
    except (OSError, ValueError, UnicodeError):
        print("Unsafe or unreadable release manifest; no deployment authorized.", file=sys.stderr)
        return 2
    errors = validate_release_candidate(candidate, sys.argv[2])
    print(json.dumps({
        "schema_version": 1,
        "status": "incomplete" if errors else "declaration_consistent_unattested",
        "release_authorized": False,
        "deployment_authorized": False,
        "errors": errors,
    }, sort_keys=True, separators=(",", ":")))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
