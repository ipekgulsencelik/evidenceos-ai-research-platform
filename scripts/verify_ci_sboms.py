"""Verify local SBOM manifest and file hashes before/after signing.

This validates an inventory bundle, not registry provenance or release approval.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import sys

from generate_ci_sboms import COMMIT, IMAGE_ID, IMAGES, MAX_BYTES, validate_bom


def read_bounded(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError("invalid artifact file")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError("invalid artifact size")
    return data


def verify_inventory(directory: Path, commit: str, *, require_config: bool = False) -> None:
    if not COMMIT.fullmatch(commit):
        raise ValueError("invalid expected commit")
    if {p.name for p in directory.iterdir()} != {
        "manifest.json", "api.cdx.json", "web.cdx.json",
    }:
        raise ValueError("unexpected inventory file set")
    manifest = json.loads(read_bounded(directory / "manifest.json", 32768))
    if not isinstance(manifest, dict) or set(manifest) != {
        "schema_version", "commit", "release_authorized", "binding", "images",
    }:
        raise ValueError("invalid manifest")
    version = manifest["schema_version"]
    bindings = {1: "local_docker_image_id_unattested",
                2: "local_docker_id_and_platform_config_unattested"}
    if (type(version) is not int or version not in bindings
            or (require_config and version != 2)
            or manifest["commit"] != commit or manifest["release_authorized"] is not False
            or manifest["binding"] != bindings[version]):
        raise ValueError("invalid manifest context")
    records = manifest["images"]
    if not isinstance(records, list) or len(records) != len(IMAGES):
        raise ValueError("invalid image records")
    expected = {tag: (key, package) for key, (tag, package) in IMAGES.items()}
    seen = set()
    for record in records:
        fields = {"image", "local_image_id", "file", "sha256", "component_count"}
        if version == 2:
            fields.add("config_digest")
        if not isinstance(record, dict) or set(record) != fields:
            raise ValueError("invalid image record")
        tag = record["image"]
        if not isinstance(tag, str) or tag not in expected or tag in seen:
            raise ValueError("unexpected image")
        seen.add(tag)
        key, package = expected[tag]
        if record["file"] != f"{key}.cdx.json":
            raise ValueError("unexpected file name")
        if not isinstance(record["local_image_id"], str) or not IMAGE_ID.fullmatch(
            record["local_image_id"]
        ):
            raise ValueError("invalid local image ID")
        if version == 2 and (not isinstance(record["config_digest"], str)
                             or not IMAGE_ID.fullmatch(record["config_digest"])):
            raise ValueError("invalid platform config digest")
        digest = record["sha256"]
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("invalid hash")
        data = read_bounded(directory / f"{key}.cdx.json", MAX_BYTES)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("inventory hash mismatch")
        count = validate_bom(json.loads(data), package)
        if type(record["component_count"]) is not int or record["component_count"] != count:
            raise ValueError("component count mismatch")


def main() -> int:
    if len(sys.argv) != 2:
        return 2
    try:
        verify_inventory(Path(sys.argv[1]), os.environ.get("GITHUB_SHA", ""))
    except (OSError, ValueError, RecursionError):
        print("SBOM inventory verification failed", file=sys.stderr)
        return 1
    print("SBOM inventory verified; release not authorized")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
