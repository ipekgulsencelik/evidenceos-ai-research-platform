"""Offline tests of manifest/file binding (no signing services)."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from verify_ci_sboms import verify_inventory


class VerifyInventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.commit = "a" * 40
        records = []
        for key, package in (("api", "fastapi"), ("web", "next")):
            name = f"{key}.cdx.json"
            data = json.dumps({
                "bomFormat": "CycloneDX", "specVersion": "1.6",
                "metadata": {"component": {"type": "container", "name": key}},
                "components": [{"name": "busybox"}, {"name": package}],
            }).encode()
            (self.path / name).write_bytes(data)
            records.append({
                "image": f"evidenceos-{key}:ci", "file": name,
                "local_image_id": "sha256:" + "b" * 64,
                "sha256": hashlib.sha256(data).hexdigest(), "component_count": 2,
            })
        self.manifest = {
            "schema_version": 1, "commit": self.commit,
            "release_authorized": False, "binding": "local_docker_image_id_unattested",
            "images": records,
        }
        self.save()

    def save(self):
        (self.path / "manifest.json").write_text(json.dumps(self.manifest))

    def test_valid(self):
        verify_inventory(self.path, self.commit)

    def test_v2_config_required_for_publication(self):
        with self.assertRaises(ValueError):
            verify_inventory(self.path, self.commit, require_config=True)
        self.manifest["schema_version"] = 2
        self.manifest["binding"] = "local_docker_id_and_platform_config_unattested"
        for record in self.manifest["images"]:
            record["config_digest"] = "sha256:" + "c" * 64
        self.save()
        verify_inventory(self.path, self.commit, require_config=True)
        self.manifest["images"][0]["config_digest"] = "invalid"
        self.save()
        with self.assertRaises(ValueError):
            verify_inventory(self.path, self.commit, require_config=True)

    def test_tampered_file(self):
        with (self.path / "api.cdx.json").open("ab") as f:
            f.write(b" ")
        with self.assertRaises(ValueError):
            verify_inventory(self.path, self.commit)

    def test_wrong_commit(self):
        with self.assertRaises(ValueError):
            verify_inventory(self.path, "c" * 40)

    def test_duplicate_image(self):
        self.manifest["images"][1] = self.manifest["images"][0]
        self.save()
        with self.assertRaises(ValueError):
            verify_inventory(self.path, self.commit)

    def test_release_authorization_rejected(self):
        self.manifest["release_authorized"] = True
        self.save()
        with self.assertRaises(ValueError):
            verify_inventory(self.path, self.commit)

    def test_path_traversal_rejected(self):
        self.manifest["images"][0]["file"] = "../api.cdx.json"
        self.save()
        with self.assertRaises(ValueError):
            verify_inventory(self.path, self.commit)

    def test_unexpected_file(self):
        (self.path / "extra.txt").touch()
        with self.assertRaises(ValueError):
            verify_inventory(self.path, self.commit)

    def test_wrong_count(self):
        self.manifest["images"][0]["component_count"] = 3
        self.save()
        with self.assertRaises(ValueError):
            verify_inventory(self.path, self.commit)


if __name__ == "__main__":
    unittest.main()
