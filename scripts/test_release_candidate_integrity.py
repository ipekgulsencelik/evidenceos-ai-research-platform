"""Zero-deployment release candidate and local Docker metadata checks."""

from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from check_local_image_integrity import main as image_cli
from check_local_image_integrity import validate_image_metadata
from release_candidate_preflight import main as release_cli
from release_candidate_preflight import validate_release_candidate

SOURCE = "a" * 40
API_REF = "ghcr.io/ipekgulsencelik/evidenceos-api@sha256:"
WEB_REF = "ghcr.io/ipekgulsencelik/evidenceos-web@sha256:"


def candidate() -> dict[str, object]:
    return {
        "schema_version": 1,
        "environment": "staging",
        "status": "candidate",
        "version": "v0.2.0-rc.1",
        "source_commit": SOURCE,
        "ci": {
            "workflow": "CI",
            "run_id": 1024,
            "head_commit": SOURCE,
            "conclusion": "success",
        },
        "images": {
            "api": {"ref": API_REF + "a" * 64, "rollback_ref": API_REF + "b" * 64},
            "web": {"ref": WEB_REF + "c" * 64, "rollback_ref": WEB_REF + "d" * 64},
        },
        "review": {
            "platform_owner": "PlatformOwner",
            "security_reviewer": "SecurityReviewer",
            "data_custodian": "DataCustodian",
            "change_ticket": "ReviewTicket001",
        },
        "checks": {
            "sbom_review_ticket": "SBOMReview001",
            "vulnerability_review_ticket": "VulnReview001",
            "migration_rehearsal_ticket": "MigrationReview001",
            "rollback_rehearsal_ticket": "RollbackReview001",
        },
    }


def image(tag: str) -> dict[str, object]:
    port = "8000/tcp" if "api" in tag else "3000/tcp"
    user = "appuser" if "api" in tag else "node"
    return {
        "Id": "sha256:" + "a" * 64,
        "Config": {
            "User": user,
            "ExposedPorts": {port: {}},
            "Cmd": ["python", "-m", "http.server"],
            "Env": ["PATH=/bin", "NODE_ENV=production"],
        },
    }


class ReleaseCandidatePreflightTests(unittest.TestCase):
    def test_synthetic_complete_draft_has_no_structure_errors(self) -> None:
        self.assertEqual(validate_release_candidate(candidate(), SOURCE), [])

    def test_invalid_sha_and_mismatched_ci_head_are_refused(self) -> None:
        self.assertIn(
            "source.invalid_expected_commit",
            validate_release_candidate(candidate(), "not-a-sha"),
        )
        draft = candidate()
        draft["ci"]["head_commit"] = "b" * 40
        self.assertIn("release.ci.commit_mismatch", validate_release_candidate(draft, SOURCE))

    def test_production_status_and_fictional_version_refused(self) -> None:
        draft = candidate()
        draft["environment"] = "production"
        draft["status"] = "approved"
        draft["version"] = "latest"
        errors = validate_release_candidate(draft, SOURCE)
        self.assertIn("release.not_staging_candidate", errors)
        self.assertIn("release.version", errors)

    def test_tag_reference_and_improper_rollback_digest_refused(self) -> None:
        draft = candidate()
        draft["images"]["api"]["ref"] = "ghcr.io/ipekgulsencelik/evidenceos-api:latest"
        draft["images"]["web"]["rollback_ref"] = "ghcr.io/ipekgulsencelik/evidenceos-web@sha256:not-a-digest"
        errors = validate_release_candidate(draft, SOURCE)
        self.assertIn("release.images.api.immutable_ref", errors)
        self.assertIn("release.images.web.immutable_rollback_ref", errors)

    def test_identical_rollback_image_is_refused(self) -> None:
        draft = candidate()
        draft["images"]["api"]["rollback_ref"] = draft["images"]["api"]["ref"]
        self.assertIn(
            "release.images.api.rollback_not_distinct",
            validate_release_candidate(draft, SOURCE),
        )

    def test_owners_must_be_distinct_and_review_tickets_present(self) -> None:
        draft = candidate()
        draft["review"]["security_reviewer"] = draft["review"]["platform_owner"]
        draft["checks"]["rollback_rehearsal_ticket"] = "UNASSIGNED"
        reasons = validate_release_candidate(draft, SOURCE)
        self.assertIn("release.review.separation_of_duties", reasons)
        self.assertIn("release.checks.rollback_rehearsal_ticket", reasons)

    def test_unrecognized_secret_fields_never_appear_in_errors(self) -> None:
        draft = candidate()
        draft["SECRET_BACKEND_TOKEN"] = "PRIVATE-CREDENTIAL"
        draft["review"]["PASSWORD"] = "PRIVATE"
        reasons = validate_release_candidate(draft, SOURCE)
        self.assertIn("release.unknown_fields", reasons)
        self.assertIn("release.review.unknown_fields", reasons)
        self.assertNotIn("PRIVATE", repr(reasons))
        self.assertNotIn("SECRET", repr(reasons))

    def test_missing_nested_objects_are_handled_safely(self) -> None:
        draft = candidate()
        draft["ci"] = None
        draft["images"] = {}
        draft["review"] = []
        reasons = validate_release_candidate(draft, SOURCE)
        self.assertIn("release.ci.not_object", reasons)
        self.assertIn("release.images.missing_fields", reasons)
        self.assertIn("release.review.not_object", reasons)

    def test_preflight_does_not_mutate_the_candidate(self) -> None:
        draft = candidate()
        original = copy.deepcopy(draft)
        self.assertEqual(validate_release_candidate(draft, SOURCE), [])
        self.assertEqual(draft, original)

    def test_cli_never_authorizes_release_even_for_complete_draft(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private.json"
            path.write_text(json.dumps(candidate()), encoding="utf-8")
            output = io.StringIO()
            with patch("sys.argv", ["release_candidate_preflight.py", str(path), SOURCE]):
                with redirect_stdout(output):
                    code = release_cli()
            record = json.loads(output.getvalue())
            self.assertEqual(code, 0)
            self.assertIs(record["release_authorized"], False)
            self.assertIs(record["deployment_authorized"], False)
            self.assertEqual(record["status"], "declaration_consistent_unattested")

    def test_cli_duplicate_keys_and_oversized_input_denied(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            for data in ('{"status":"candidate","status":"approved"}',
                         '{"secret":"PRIVATE"}' + " " * 33000):
                path.write_text(data, encoding="utf-8")
                error = io.StringIO()
                with patch("sys.argv", ["release_candidate_preflight.py", str(path), SOURCE]):
                    with redirect_stderr(error):
                        code = release_cli()
                self.assertEqual(code, 2)
                self.assertNotIn("PRIVATE", error.getvalue())


class LocalImageIntegrityTests(unittest.TestCase):
    def test_expected_nonroot_metadata_for_two_local_images(self) -> None:
        for tag in ("evidenceos-api:ci", "evidenceos-web:ci"):
            with self.subTest(tag=tag):
                self.assertEqual(validate_image_metadata(tag, image(tag)), [])

    def test_root_or_empty_image_user_is_refused(self) -> None:
        for user in (
            "", "root", "0", "0:0", "0:appuser", None,
            "root:appuser", "ROOT:1000", "root:", ":1000",
        ):
            with self.subTest(user=user):
                metadata = image("evidenceos-api:ci")
                metadata["Config"]["User"] = user
                self.assertIn(
                    "image.root_user",
                    validate_image_metadata("evidenceos-api:ci", metadata),
                )

    def test_mismatched_ports_and_missing_command_refused(self) -> None:
        metadata = image("evidenceos-web:ci")
        metadata["Config"]["ExposedPorts"] = {"8000/tcp": {}}
        metadata["Config"]["Cmd"] = []
        errors = validate_image_metadata("evidenceos-web:ci", metadata)
        self.assertIn("image.unexpected_ports", errors)
        self.assertIn("image.missing_command", errors)

    def test_credential_bearing_env_keys_are_refused_without_leaking_values(self) -> None:
        metadata = image("evidenceos-api:ci")
        metadata["Config"]["Env"].append("GROQ_API_KEY=PRIVATE-SECRET")
        errors = validate_image_metadata("evidenceos-api:ci", metadata)
        self.assertIn("image.credential_environment", errors)
        self.assertNotIn("PRIVATE", repr(errors))

    def test_invalid_id_or_container_metadata_is_refused(self) -> None:
        metadata = image("evidenceos-api:ci")
        metadata["Id"] = "sha256:invalid"
        self.assertIn(
            "image.invalid_id",
            validate_image_metadata("evidenceos-api:ci", metadata),
        )
        self.assertEqual(
            validate_image_metadata("evidenceos-api:ci", []),
            ["image.invalid_input"],
        )

    def test_cli_missing_images_avoids_docker_diagnostic_leaks(self) -> None:
        from subprocess import CalledProcessError

        error = CalledProcessError(1, ["docker"], stderr="SECRET CREDENTIAL")
        output = io.StringIO()
        with (
            patch("sys.argv", ["check_local_image_integrity.py",
                               "evidenceos-api:ci", "evidenceos-web:ci"]),
            patch("subprocess.run", side_effect=error),
            redirect_stdout(output),
        ):
            code = image_cli()
        self.assertEqual(code, 1)
        self.assertIn("image.inspect_unavailable", output.getvalue())
        self.assertNotIn("SECRET CREDENTIAL", output.getvalue())
        self.assertIn('"release_authorized":false', output.getvalue())


if __name__ == "__main__":
    unittest.main()
