"""Offline registry binding checks; never connect to a registry."""
import copy
import unittest

from publish_registry_candidates import parse_push_digest, validate_registry_manifest


class RegistryBindingTests(unittest.TestCase):
    def setUp(self):
        self.local = "sha256:" + "a" * 64
        self.digest = "sha256:" + "b" * 64
        self.manifest = {
            "schemaVersion": 2,
            "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "config": {"digest": self.local},
            "layers": [{"digest": self.digest}],
        }

    def test_valid_manifest(self):
        validate_registry_manifest(self.manifest, self.local)

    def test_invalid_manifests(self):
        for field, value in (
            ("schemaVersion", 1), ("mediaType", "application/vnd.oci.image.index.v1+json"),
            ("config", {"digest": self.digest}), ("layers", []),
            ("layers", [{"digest": "invalid"}]),
        ):
            with self.subTest(field=field):
                data = copy.deepcopy(self.manifest)
                data[field] = value
                with self.assertRaises(ValueError):
                    validate_registry_manifest(data, self.local)

    def test_parse_push(self):
        line = f"candidate: digest: {self.digest} size: 123"
        self.assertEqual(parse_push_digest("layer: Pushed\n" + line), self.digest)
        for bad in ("", line + "\n" + line, "candidate: digest: invalid size: 1"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_push_digest(bad)


if __name__ == "__main__":
    unittest.main()
