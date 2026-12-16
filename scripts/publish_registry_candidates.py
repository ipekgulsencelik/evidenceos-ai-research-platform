"""Bind a candidate registry manifest to the tested local image config ID."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile

from generate_ci_sboms import IMAGE_ID, IMAGES, PLATFORM, image_config_digest, image_id
from verify_ci_sboms import verify_inventory

REPOSITORY = "ghcr.io/ipekgulsencelik/evidenceos-"
MEDIA_TYPES = {
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
}


class RegistryValidationError(ValueError):
    """Fixed, non-sensitive registry validation failure reason."""


def validate_registry_manifest(manifest: object, config_digest: str) -> None:
    if not IMAGE_ID.fullmatch(config_digest):
        raise RegistryValidationError("invalid local ID")
    if not isinstance(manifest, dict) or manifest.get("schemaVersion") != 2:
        raise RegistryValidationError("invalid registry manifest")
    media_type = manifest.get("mediaType")
    if not isinstance(media_type, str) or media_type not in MEDIA_TYPES:
        raise RegistryValidationError("expected single-platform image manifest")
    config = manifest.get("config")
    if not isinstance(config, dict) or config.get("digest") != config_digest:
        raise RegistryValidationError("registry config does not match tested image")
    layers = manifest.get("layers")
    if not isinstance(layers, list) or not layers:
        raise RegistryValidationError("missing layers")
    for layer in layers:
        if not isinstance(layer, dict) or not isinstance(layer.get("digest"), str):
            raise RegistryValidationError("invalid layer descriptor")
        if not IMAGE_ID.fullmatch(layer["digest"]):
            raise RegistryValidationError("invalid layer digest")


def parse_push_digest(output: str) -> str:
    values = re.findall(r"(?m)^\S+: digest: (sha256:[0-9a-f]{64}) size: [0-9]+\s*$", output)
    if len(values) != 1:
        raise RegistryValidationError("expected exactly one registry push digest")
    return values[0]


def run(args: list[str], timeout: int = 120, *, stage: str) -> str:
    # Stage labels are fixed by the caller. Never log command arguments,
    # credentials, registry response bodies or captured stdout here.
    print(f"Registry step: {stage}", file=sys.stderr, flush=True)
    try:
        return subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE,
                              timeout=timeout).stdout
    except subprocess.CalledProcessError as exc:
        print(f"Registry step failed: {stage} (exit {exc.returncode})",
              file=sys.stderr, flush=True)
        raise
    except subprocess.TimeoutExpired:
        print(f"Registry step timed out: {stage}", file=sys.stderr, flush=True)
        raise


def require_tested_platform(tag: str) -> None:
    platform = run(["docker", "image", "inspect", "--format",
                    "{{.Os}}/{{.Architecture}}", tag],
                   stage="inspect loaded platform").strip()
    if platform != PLATFORM:
        raise RegistryValidationError("loaded image platform is not linux/amd64")


def push_candidate(candidate: str, key: str) -> str:
    # Docker API 1.46+: push only the tested platform, never the index.
    return run(["docker", "push", "--platform", PLATFORM, candidate], 600,
               stage=f"{key}: push")


def main() -> int:
    import os
    if len(sys.argv) != 2:
        return 2
    directory = Path(sys.argv[1])
    commit = os.environ.get("GITHUB_SHA", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "")
    if (os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch"
            or os.environ.get("GITHUB_REF") != "refs/heads/main"
            or os.environ.get("GITHUB_REPOSITORY") != "ipekgulsencelik/evidenceos-ai-research-platform"
            or os.environ.get("REF_PROTECTED") != "true"
            or not re.fullmatch(r"[1-9][0-9]*", run_id)
            or not re.fullmatch(r"[1-9][0-9]*", attempt)):
        print("Registry publication policy rejected", file=sys.stderr)
        return 1
    try:
        verify_inventory(directory, commit, require_config=True)
        records = json.loads((directory / "manifest.json").read_bytes())["images"]
        by_tag = {record["image"]: record["local_image_id"] for record in records}
        configs = {record["image"]: record["config_digest"] for record in records}
        # Verify both loaded images before publishing either one.
        for tag, _ in IMAGES.values():
            require_tested_platform(tag)
            if image_id(tag) != by_tag[tag]:
                raise RegistryValidationError("loaded image ID mismatch")
            if image_config_digest(tag) != configs[tag] or image_id(tag) != by_tag[tag]:
                raise RegistryValidationError("loaded platform config mismatch")
        results = {}
        for key, (tag, _) in IMAGES.items():
            name = REPOSITORY + key
            candidate = f"{name}:candidate-{commit}-{run_id}-{attempt}"
            run(["docker", "tag", tag, candidate], stage=f"{key}: tag")
            output = push_candidate(candidate, key)
            print(f"Registry step: {key}: parse push digest", file=sys.stderr, flush=True)
            digest = parse_push_digest(output)
            immutable = f"{name}@{digest}"
            raw = run(["docker", "buildx", "imagetools", "inspect", "--raw", immutable],
                      stage=f"{key}: inspect immutable manifest")
            print(f"Registry step: {key}: validate manifest binding",
                  file=sys.stderr, flush=True)
            validate_registry_manifest(json.loads(raw), configs[tag])
            run(["docker", "pull", immutable], 600, stage=f"{key}: pull immutable digest")
            print(f"Registry step: {key}: validate pulled config digest",
                  file=sys.stderr, flush=True)
            require_tested_platform(immutable)
            if image_config_digest(immutable) != configs[tag]:
                raise RegistryValidationError("registry pull config digest mismatch")
            results[key] = digest
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
            for key, digest in results.items():
                stream.write(f"{key}_digest={digest}\n")
        print(json.dumps({"registry_digests": results, "release_authorized": False}))
    except RegistryValidationError as exc:
        print(f"Registry validation failed: {exc}", file=sys.stderr, flush=True)
        return 1
    except (OSError, ValueError, subprocess.SubprocessError, tarfile.TarError, RecursionError):
        print("Registry candidate publication or binding failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
