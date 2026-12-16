"""Offline structural regression tests for the CI SBOM acceptance gate."""
import copy
import unittest

from generate_ci_sboms import validate_bom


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
