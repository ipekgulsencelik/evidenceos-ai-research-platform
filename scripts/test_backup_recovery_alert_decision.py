"""Offline alert-decision tests: fixed output fields, no secrets or network."""

from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from backup_recovery_alert_decision import TOP_LEVEL, decision_record, main
from test_backup_recovery_evidence import NOW, evidence
from test_backup_policy_contract import valid_synthetic_policy


class BackupRecoveryAlertDecisionTests(unittest.TestCase):
    def test_consistent_self_reported_evidence_never_claims_certification(self) -> None:
        policy = valid_synthetic_policy()
        observation = evidence()
        before = copy.deepcopy(observation)
        report = decision_record(policy, observation, now=NOW)
        self.assertEqual(set(report), TOP_LEVEL)
        self.assertEqual(report["decision"], "consistent_unattested")
        self.assertEqual(report["assurance"], "self_reported_untrusted")
        self.assertEqual(report["severity"], "none")
        self.assertEqual(report["families"], [])
        self.assertEqual(report["reason_codes"], [])
        self.assertEqual(observation, before)

    def test_missing_wal_and_stale_recovery_are_critical_and_block_release(self) -> None:
        observation = evidence()
        observation["wal"]["last_contiguous_at"] = "2026-01-01T10:00:00Z"
        result = decision_record(valid_synthetic_policy(), observation, now=NOW)
        self.assertEqual(result["decision"], "block_release")
        self.assertEqual(result["severity"], "critical")
        self.assertIn("wal_archiving", result["families"])
        self.assertIn("recovery_point", result["families"])
        self.assertIn("wal.archive_gap_exceeded", result["reason_codes"])
        self.assertIn("recovery.recoverable_point_too_old", result["reason_codes"])

    def test_stale_observation_always_blocks_release(self) -> None:
        report = decision_record(
            valid_synthetic_policy(), evidence(), now=NOW + timedelta(minutes=6)
        )
        self.assertEqual(report["severity"], "critical")
        self.assertIn("observation_integrity", report["families"])

    def test_rehearsal_failure_is_warning_but_still_blocks_release(self) -> None:
        observation = evidence()
        observation["restore"]["audit_verified"] = False
        report = decision_record(valid_synthetic_policy(), observation, now=NOW)
        self.assertEqual(report["decision"], "block_release")
        self.assertEqual(report["severity"], "warning")
        self.assertEqual(report["families"], ["recovery_drill"])
        self.assertEqual(report["reason_codes"], ["restore.audit_verified.unverified"])

    def test_invalid_policy_blocks_without_emitting_contents(self) -> None:
        policy = valid_synthetic_policy()
        policy["storage"]["encrypted_at_rest"] = False
        report = decision_record(policy, evidence(), now=NOW)
        self.assertEqual(report["reason_codes"], ["policy.invalid"])
        self.assertEqual(report["families"], ["policy_configuration"])
        self.assertEqual(report["severity"], "critical")

    def test_unknown_evidence_keys_and_values_never_enter_output(self) -> None:
        observation = evidence()
        observation["password=SUPERSECRET"] = "Bearer REALLY_SECRET_TOKEN"
        report = decision_record(valid_synthetic_policy(), observation, now=NOW)
        body = json.dumps(report)
        self.assertNotIn("SUPERSECRET", body)
        self.assertNotIn("REALLY_SECRET_TOKEN", body)
        self.assertIn("evidence.unknown_fields", report["reason_codes"])
        self.assertEqual(report["decision"], "block_release")

    def test_unusable_clock_is_critical(self) -> None:
        report = decision_record(
            valid_synthetic_policy(), evidence(), now=NOW.replace(tzinfo=None)
        )
        self.assertEqual(report["families"], ["clock_integrity"])
        self.assertEqual(report["decision"], "block_release")

    def test_cli_rejects_untrusted_fields_without_echoing_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            policy_file = Path(directory) / "policy.json"
            evidence_file = Path(directory) / "evidence.json"
            policy_file.write_text(json.dumps(valid_synthetic_policy()), encoding="utf-8")
            sample = evidence()
            sample["secret_access_key"] = "MY-HIDDEN-TOKEN"
            evidence_file.write_text(json.dumps(sample), encoding="utf-8")
            output = io.StringIO()
            with (
                patch(
                    "sys.argv",
                    ["backup_recovery_alert_decision.py", str(policy_file), str(evidence_file)],
                ),
                redirect_stdout(output),
            ):
                exit_code = main()
            self.assertEqual(exit_code, 1)
            payload = json.loads(output.getvalue())
            self.assertEqual(payload["decision"], "block_release")
            self.assertNotIn("MY-HIDDEN-TOKEN", output.getvalue())
            self.assertNotIn("secret_access_key", output.getvalue())

    def test_cli_rejects_duplicate_fields_without_leaking_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "evidence.json"
            file.write_text('{"password":"SECRET","password":"SECRET"}', encoding="utf-8")
            out = io.StringIO()
            with (
                patch("sys.argv", ["backup_recovery_alert_decision.py", str(file), str(file)]),
                redirect_stderr(out),
            ):
                code = main()
            self.assertEqual(code, 2)
            self.assertNotIn("SECRET", out.getvalue())


if __name__ == "__main__":
    unittest.main()
