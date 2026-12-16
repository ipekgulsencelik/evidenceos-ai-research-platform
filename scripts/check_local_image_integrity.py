"""Check *locally built* CI container metadata with no registry access.

These checks do not establish image provenance, vulnerability status, signed
SBOMs, registry digests, or production runtime security. They reject obvious
unsafe image metadata before a later independent release review.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from typing import Any

_TAGS = ("evidenceos-api:ci", "evidenceos-web:ci")
_ID = re.compile(r"^sha256:[0-9a-f]{64}$")
_SECRET_KEY_TERMS = ("PASSWORD", "SECRET", "API_KEY", "TOKEN", "PRIVATE_KEY", "CREDENTIAL")
_EXPECTED_PORTS = {"evidenceos-api:ci": "8000/tcp", "evidenceos-web:ci": "3000/tcp"}


def validate_image_metadata(tag: str, image: object) -> list[str]:
    """Pure validation; return only fixed error codes, never image values."""
    errors: list[str] = []
    if tag not in _TAGS or not isinstance(image, dict):
        return ["image.invalid_input"]
    if not isinstance(image.get("Id"), str) or _ID.fullmatch(image["Id"]) is None:
        errors.append("image.invalid_id")

    config = image.get("Config")
    if not isinstance(config, dict):
        return sorted(errors + ["image.missing_config"])

    user = config.get("User")
    # Only the user part decides: "root:<group>" and "0:<group>" are root.
    if not isinstance(user, str) or not user or user.split(":", 1)[0].strip().lower() in {
        "", "root", "0",
    }:
        errors.append("image.root_user")

    ports = config.get("ExposedPorts")
    if not isinstance(ports, dict) or set(ports) != {_EXPECTED_PORTS[tag]}:
        errors.append("image.unexpected_ports")

    cmd = config.get("Cmd")
    if not isinstance(cmd, list) or not cmd or not all(
        isinstance(part, str) and part for part in cmd
    ):
        errors.append("image.missing_command")

    environment = config.get("Env")
    if not isinstance(environment, list) or len(environment) > 128:
        errors.append("image.invalid_environment")
    else:
        for item in environment:
            if not isinstance(item, str) or "=" not in item:
                errors.append("image.invalid_environment")
                continue
            key = item.split("=", 1)[0].upper()
            if any(sensitive in key for sensitive in _SECRET_KEY_TERMS):
                errors.append("image.credential_environment")
    return sorted(set(errors))


def main() -> int:
    if sys.argv[1:] != list(_TAGS):
        print("Usage: python scripts/check_local_image_integrity.py evidenceos-api:ci evidenceos-web:ci", file=sys.stderr)
        return 2
    failures: list[str] = []
    for tag in _TAGS:
        try:
            output = subprocess.run(
                ["docker", "image", "inspect", "--format", "{{json .}}", tag],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            ).stdout
            if len(output) > 256 * 1024:
                raise ValueError("Oversized local image metadata")
            image: Any = json.loads(output)
            failures.extend(validate_image_metadata(tag, image))
        except (OSError, ValueError, subprocess.SubprocessError):
            failures.append("image.inspect_unavailable")
    errors = sorted(set(failures))
    print(json.dumps({
        "schema_version": 1,
        "status": "unsafe" if errors else "local_metadata_consistent_unattested",
        "release_authorized": False,
        "errors": errors,
    }, sort_keys=True, separators=(",", ":")))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
