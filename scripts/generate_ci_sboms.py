"""Create local image-bound CI inventories; never authorize a release."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

IMAGES = {"api": ("evidenceos-api:ci", "fastapi"), "web": ("evidenceos-web:ci", "next")}
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
MAX_BYTES = 32 * 1024 * 1024
PLATFORM = "linux/amd64"


def validate_bom(bom: object, expected_package: str) -> int:
    """Check a bounded structural subset and package presence, not full schema."""
    if not isinstance(bom, dict) or bom.get("bomFormat") != "CycloneDX":
        raise ValueError("invalid CycloneDX document")
    if bom.get("specVersion") not in {"1.4", "1.5", "1.6", "1.7"}:
        raise ValueError("unsupported CycloneDX version")
    metadata = bom.get("metadata")
    if not isinstance(metadata, dict):
        raise ValueError("missing metadata")
    root = metadata.get("component")
    if not isinstance(root, dict) or root.get("type") != "container" or not root.get("name"):
        raise ValueError("missing container root")
    components = bom.get("components")
    if not isinstance(components, list) or not 1 <= len(components) <= 100_000:
        raise ValueError("invalid component inventory")
    names = set()
    for component in components:
        if not isinstance(component, dict):
            raise ValueError("invalid component")
        name = component.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("missing component name")
        names.add(name.lower())
    if not {"busybox", expected_package}.issubset(names):
        raise ValueError("missing expected OS or application package")
    return len(components)


def run_command(args: list[str], timeout: int) -> str:
    return subprocess.run(args, check=True, capture_output=True, text=True,
                          timeout=timeout).stdout.strip()


def image_id(tag: str) -> str:
    value = run_command(["docker", "image", "inspect", "--format", "{{.Id}}", tag], 30)
    if not IMAGE_ID.fullmatch(value):
        raise ValueError("invalid local image ID")
    return value


def archive_config_digest(path: Path) -> str:
    """Hash the exact platform config bytes, without extracting any archive paths."""
    with tarfile.open(path, "r:") as archive:
        def read_member(name: str, limit: int) -> bytes:
            members = [member for member in archive.getmembers() if member.name == name]
            if len(members) != 1 or not members[0].isreg():
                raise ValueError("invalid image archive member")
            if not 0 < members[0].size <= limit:
                raise ValueError("invalid image archive member size")
            stream = archive.extractfile(members[0])
            if stream is None:
                raise ValueError("missing image archive member")
            with stream:
                return stream.read(limit + 1)

        records = json.loads(read_member("manifest.json", 1024 * 1024))
        if not isinstance(records, list) or len(records) != 1:
            raise ValueError("expected one platform archive record")
        record = records[0]
        if not isinstance(record, dict):
            raise ValueError("invalid platform archive record")
        name = record.get("Config")
        if not isinstance(name, str) or not re.fullmatch(
            r"(?:blobs/sha256/[0-9a-f]{64}|[0-9a-f]{64}\.json)", name
        ):
            raise ValueError("invalid image config path")
        data = read_member(name, 4 * 1024 * 1024)
        digest = hashlib.sha256(data).hexdigest()
        if name not in {f"blobs/sha256/{digest}", f"{digest}.json"}:
            raise ValueError("image config filename digest mismatch")
        config = json.loads(data)
        if not isinstance(config, dict) or (config.get("os"), config.get("architecture")) != ("linux", "amd64"):
            raise ValueError("invalid image config platform")
        rootfs = config.get("rootfs")
        if not isinstance(rootfs, dict) or rootfs.get("type") != "layers":
            raise ValueError("invalid image config rootfs")
        diff_ids = rootfs.get("diff_ids")
        if not isinstance(diff_ids, list) or not diff_ids or any(
            not isinstance(item, str) or not IMAGE_ID.fullmatch(item) for item in diff_ids
        ):
            raise ValueError("invalid image config layer IDs")
        return "sha256:" + digest


def image_config_digest(ref: str) -> str:
    # The local image ID may identify a manifest/index rather than config bytes.
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "image.tar"
        subprocess.run(["docker", "image", "save", "--platform", PLATFORM,
                        "--output", str(path), ref], check=True, timeout=180)
        return archive_config_digest(path)


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python scripts/generate_ci_sboms.py OUTPUT_DIRECTORY", file=sys.stderr)
        return 2
    commit = os.environ.get("GITHUB_SHA", "")
    if not COMMIT.fullmatch(commit):
        print("Invalid CI commit", file=sys.stderr)
        return 2
    out = Path(sys.argv[1])
    try:
        out.mkdir(mode=0o700, parents=False, exist_ok=False)
        records = []
        for key, (tag, expected_package) in IMAGES.items():
            before = image_id(tag)
            config_digest = image_config_digest(tag)
            if image_id(tag) != before:
                raise ValueError("local image tag changed during config export")
            target = out / f"{key}.cdx.json"
            # Scan the immutable local image ID, not a remote tag or a source tree.
            subprocess.run(
                ["trivy", "image", "--image-src", "docker", "--format", "cyclonedx",
                 "--timeout", "5m0s", "--output", str(target), before],
                check=True, timeout=330,
            )
            if image_id(tag) != before:
                raise ValueError("local image tag changed")
            if not 0 < target.stat().st_size <= MAX_BYTES:
                raise ValueError("invalid SBOM size")
            data = target.read_bytes()
            count = validate_bom(json.loads(data), expected_package)
            records.append({
                "image": tag, "local_image_id": before, "config_digest": config_digest,
                "file": target.name,
                "sha256": hashlib.sha256(data).hexdigest(), "component_count": count,
            })
        manifest = {"schema_version": 2, "commit": commit, "release_authorized": False,
                    "binding": "local_docker_id_and_platform_config_unattested", "images": records}
        (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                           encoding="utf-8")
        print(json.dumps(manifest, sort_keys=True))
    except (OSError, ValueError, subprocess.SubprocessError, tarfile.TarError, RecursionError):
        print("CI SBOM generation or validation failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
