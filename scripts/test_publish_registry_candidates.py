"""Offline registry binding checks; never connect to a registry."""
import copy
import io
import subprocess
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

from publish_registry_candidates import (
    RegistryValidationError, parse_push_digest, push_candidate, require_tested_platform,
    run, validate_registry_manifest,
)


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

    def test_registry_command_failure_reports_stage_without_captured_output(self):
        args = ["docker", "push", "not-logged"]
        failure = subprocess.CalledProcessError(1, args, output="private-output")
        stderr = io.StringIO()
        with patch("publish_registry_candidates.subprocess.run", side_effect=failure):
            with redirect_stderr(stderr), self.assertRaises(subprocess.CalledProcessError):
                run(args, 600, stage="api: push")
        self.assertIn("Registry step failed: api: push (exit 1)", stderr.getvalue())
        self.assertNotIn("private-output", stderr.getvalue())
        self.assertNotIn("not-logged", stderr.getvalue())

    def test_registry_command_timeout_reports_stage(self):
        args = ["docker", "pull", "not-logged"]
        stderr = io.StringIO()
        with patch("publish_registry_candidates.subprocess.run",
                   side_effect=subprocess.TimeoutExpired(args, 600)):
            with redirect_stderr(stderr), self.assertRaises(subprocess.TimeoutExpired):
                run(args, 600, stage="web: pull immutable digest")
        self.assertIn("Registry step timed out: web: pull immutable digest", stderr.getvalue())
        self.assertNotIn("not-logged", stderr.getvalue())

    def test_fixed_validation_reasons(self):
        for field, value, reason in (
            ("mediaType", "application/vnd.oci.image.index.v1+json", "expected single-platform image manifest"),
            ("mediaType", [], "expected single-platform image manifest"),
            ("config", {"digest": self.digest}, "registry config does not match tested image"),
            ("layers", [], "missing layers"),
        ):
            with self.subTest(field=field, value=value):
                data = copy.deepcopy(self.manifest)
                data[field] = value
                with self.assertRaisesRegex(RegistryValidationError, reason):
                    validate_registry_manifest(data, self.local)

    def test_push_selects_only_tested_platform(self):
        with patch("publish_registry_candidates.run", return_value="output") as command:
            self.assertEqual(push_candidate("candidate", "api"), "output")
        command.assert_called_once_with(
            ["docker", "push", "--platform", "linux/amd64", "candidate"], 600,
            stage="api: push",
        )

    def test_loaded_platform_must_match(self):
        for platform in ("linux/amd64", "linux/arm64", "windows/amd64", ""):
            with self.subTest(platform=platform):
                with patch("publish_registry_candidates.run", return_value=platform + "\n") as command:
                    if platform == "linux/amd64":
                        require_tested_platform("local")
                    else:
                        with self.assertRaisesRegex(RegistryValidationError, "platform is not"):
                            require_tested_platform("local")
                    command.assert_called_once_with(
                        ["docker", "image", "inspect", "--format",
                         "{{.Os}}/{{.Architecture}}", "local"],
                        stage="inspect loaded platform",
                    )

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
