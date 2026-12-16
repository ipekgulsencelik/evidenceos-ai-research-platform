"""Offline structural regression tests for the CI SBOM acceptance gate."""
import copy
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

from generate_ci_sboms import archive_config_digest, validate_bom


class ArchiveConfigTests(unittest.TestCase):
    def test_config_bytes_binding_and_rejections(self):
        for case in ("oci", "legacy", "wrong-platform", "wrong-name", "duplicate", "multiple"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "image.tar"
                data = json.dumps({"os": "linux",
                                   "architecture": "arm64" if case == "wrong-platform" else "amd64",
                                   "rootfs": {"type": "layers", "diff_ids": ["sha256:" + "a" * 64]}}).encode()
                digest = hashlib.sha256(data).hexdigest()
                name = digest + ".json" if case == "legacy" else "blobs/sha256/" + digest
                if case == "wrong-name":
                    name = "blobs/sha256/" + "0" * 64
                records = [{"Config": name}]
                if case == "multiple":
                    records *= 2
                with tarfile.open(path, "w") as archive:
                    def add(member_name, value):
                        member = tarfile.TarInfo(member_name)
                        member.size = len(value)
                        archive.addfile(member, io.BytesIO(value))
                    add("manifest.json", json.dumps(records).encode())
                    add(name, data)
                    if case == "duplicate":
                        add(name, data)
                if case in {"oci", "legacy"}:
                    self.assertEqual(archive_config_digest(path), "sha256:" + digest)
                else:
                    with self.assertRaises(ValueError):
                        archive_config_digest(path)


class SbomContractTests(unittest.TestCase):
    def setUp(self):
        self.bom = {
            "bomFormat": "CycloneDX", "specVersion": "1.6",
            "metadata": {"component": {"type": "container", "name": "image"}},
            "components": [{"name": "busybox"}, {"name": "fastapi"}],
        }

    def test_expected_packages(self):
        self.assertEqual(validate_bom(self.bom, "fastapi"), 2)
        with self.assertRaises(ValueError):
            validate_bom(self.bom, "next")

    def test_reject_invalid_envelopes(self):
        for field, value in (
            ("bomFormat", "SPDX"), ("specVersion", "unknown"),
            ("metadata", {}), ("components", []), ("components", [None]),
            ("components", [{"name": ""}]),
        ):
            with self.subTest(field=field, value=value):
                candidate = copy.deepcopy(self.bom)
                candidate[field] = value
                with self.assertRaises(ValueError):
                    validate_bom(candidate, "fastapi")

    def test_reject_missing_os_package(self):
        self.bom["components"] = [{"name": "fastapi"}]
        with self.assertRaises(ValueError):
            validate_bom(self.bom, "fastapi")


if __name__ == "__main__":
    unittest.main()
