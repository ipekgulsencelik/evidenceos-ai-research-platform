"""Strict, deterministic synthetic tests for offline backup alarm lifecycle."""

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

from backup_alert_lifecycle import advance_lifecycle, main, validate_prior_state
from test_backup_recovery_evidence import NOW, evidence
from test_backup_policy_contract import valid_synthetic_policy


def blocked_policy() -> dict[str, object]:
    policy = valid_synthetic_policy()
    policy["storage"]["immutable"] = False
    return policy


def evolve(
    previous: object = None,
    *,
    elapsed_minutes: int = 0,
    policy: object = None,
    observation: object = None,
) -> dict[str, object]:
    return advance_lifecycle(
        blocked_policy() if policy is None else policy,
        evidence() if observation is None else observation,
        previous,
        now=NOW + timedelta(minutes=elapsed_minutes),
    )


class BackupAlertLifecycleTests(unittest.TestCase):
    def test_new_failing_incident_raises_once(self) -> None:
        first = evolve()
        self.assertEqual(first["action"], "raise")
        self.assertEqual(first["release_decision"], "block_release")
        self.assertEqual(first["assurance"], "self_reported_untrusted")
        self.assertEqual(first["state"]["phase"], "firing")
        self.assertEqual(first["state"]["last_checked_at"], "2026-01-01T12:00:00Z")
        self.assertEqual(first["state"]["first_detected_at"], "2026-01-01T12:00:00Z")
        self.assertEqual(first["severity"], "critical")
        self.assertNotIn("storage", json.dumps(first))

    def test_repeated_identical_failure_suppressed_until_escalation(self) -> None:
        first = evolve()
        second = evolve(first["state"], elapsed_minutes=5)
        self.assertEqual(second["action"], "suppress")
        self.assertEqual(second["state"]["last_emitted_at"], first["state"]["last_emitted_at"])
        self.assertEqual(second["state"]["last_checked_at"], "2026-01-01T12:05:00Z")

        third = evolve(second["state"], elapsed_minutes=30)
        self.assertEqual(third["action"], "escalate")
        self.assertTrue(third["state"]["escalated"])

        fourth = evolve(third["state"], elapsed_minutes=31)
        self.assertEqual(fourth["action"], "suppress")
        self.assertTrue(fourth["state"]["escalated"])

        fifth = evolve(fourth["state"], elapsed_minutes=91)
        self.assertEqual(fifth["action"], "remind")
        self.assertEqual(fifth["state"]["last_emitted_at"], "2026-01-01T13:31:00Z")

    def test_new_failure_fingerprint_updates_without_resetting_first_detection(self) -> None:
        sample = evidence()
        sample["restore"]["audit_verified"] = False
        first = evolve(policy=valid_synthetic_policy(), observation=sample)
        self.assertEqual(first["action"], "raise")
        self.assertEqual(first["severity"], "warning")
        sample2 = evidence()
        sample2["restore"]["schema_verified"] = False
        second = evolve(
            first["state"],
            elapsed_minutes=1,
            policy=valid_synthetic_policy(),
            observation=sample2,
        )
        self.assertEqual(second["action"], "update")
        self.assertNotEqual(
            first["state"]["incident_fingerprint"], second["state"]["incident_fingerprint"]
        )
        self.assertEqual(
            second["state"]["first_detected_at"], first["state"]["first_detected_at"]
        )

    def test_unattested_recovery_is_held_and_not_auto_resolved(self) -> None:
        broken = evidence()
        broken["restore"]["audit_verified"] = False
        first = evolve(policy=valid_synthetic_policy(), observation=broken)
        self.assertEqual(first["action"], "raise")

        recovered = evolve(
            first["state"],
            elapsed_minutes=1,
            policy=valid_synthetic_policy(),
        )
        self.assertEqual(recovered["action"], "recovery_candidate")
        self.assertEqual(recovered["state"]["phase"], "recovery_candidate")
        self.assertEqual(recovered["release_decision"], "block_release")

        holding = evolve(
            recovered["state"],
            elapsed_minutes=2,
            policy=valid_synthetic_policy(),
        )
        self.assertEqual(holding["action"], "hold_recovery")
        self.assertEqual(holding["state"]["phase"], "recovery_candidate")
        self.assertIsNotNone(holding["state"]["incident_fingerprint"])

        reopened = evolve(
            holding["state"],
            elapsed_minutes=3,
            policy=valid_synthetic_policy(),
            observation=broken,
        )
        self.assertEqual(reopened["action"], "reopen")
        self.assertEqual(reopened["state"]["phase"], "firing")
        self.assertEqual(reopened["release_decision"], "block_release")

    def test_initial_consistent_observation_not_release_authorization(self) -> None:
        result = evolve(policy=valid_synthetic_policy())
        self.assertEqual(result["action"], "no_alert")
        self.assertEqual(result["state"]["phase"], "normal")
        self.assertIsNone(result["state"]["incident_fingerprint"])
        self.assertEqual(result["release_decision"], "block_release")
        self.assertEqual(result["assurance"], "self_reported_untrusted")

    def test_prior_state_rejects_unknown_keys_and_secret_values(self) -> None:
        state = evolve()["state"]
        modified = copy.deepcopy(state)
        modified["Authorization"] = "Bearer MOST_SECRET"
        with self.assertRaisesRegex(ValueError, "Invalid lifecycle state shape") as cm:
            validate_prior_state(modified, now=NOW)
        self.assertNotIn("MOST_SECRET", str(cm.exception))

    def test_prior_state_rejects_replays_future_time_and_invalid_fingerprint(self) -> None:
        state = evolve()["state"]
        with self.assertRaises(ValueError):
            validate_prior_state(state, now=NOW - timedelta(seconds=1))
        with self.assertRaises(ValueError):
            validate_prior_state(state, now=NOW + timedelta(days=8))
        bad = dict(state, incident_fingerprint="not-a-valid-digest")
        with self.assertRaises(ValueError):
            validate_prior_state(bad, now=NOW)
        bad = dict(state, first_detected_at="2026-01-01T13:00:00Z")
        with self.assertRaises(ValueError):
            validate_prior_state(bad, now=NOW)

    def test_invalid_clock_and_thresholds_fail_closed(self) -> None:
        with self.assertRaises(ValueError):
            advance_lifecycle(
                blocked_policy(), evidence(), None, now=NOW.replace(tzinfo=None)
            )
        with self.assertRaises(ValueError):
            advance_lifecycle(
                blocked_policy(),
                evidence(),
                None,
                now=NOW,
                escalate_after=timedelta(),
            )
        with self.assertRaises(ValueError):
            advance_lifecycle(
                blocked_policy(),
                evidence(),
                None,
                now=NOW,
                remind_after=timedelta(),
            )

    def test_state_and_evidence_not_mutated(self) -> None:
        state = evolve()["state"]
        original = copy.deepcopy(state)
        report = evolve(state, elapsed_minutes=1)
        self.assertEqual(state, original)
        self.assertIsNot(state, report["state"])

    def test_cli_fails_closed_even_on_consistent_unattested(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            policy_path = Path(directory) / "policy.json"
            evidence_path = Path(directory) / "evidence.json"
            policy_path.write_text(json.dumps(valid_synthetic_policy()), encoding="utf-8")
            sample = evidence()
            sample["Authorization=ULTRA_SECRET"] = "hidden-key"
            evidence_path.write_text(json.dumps(sample), encoding="utf-8")
            output = io.StringIO()
            with (
                patch(
                    "sys.argv",
                    [
                        "backup_alert_lifecycle.py",
                        str(policy_path),
                        str(evidence_path),
                    ],
                ),
                redirect_stdout(output),
            ):
                rc = main()
            self.assertEqual(rc, 1)
            self.assertNotIn("ULTRA_SECRET", output.getvalue())
            self.assertNotIn("hidden-key", output.getvalue())
            record = json.loads(output.getvalue())
            self.assertEqual(record["release_decision"], "block_release")

    def test_cli_refuses_secret_bearing_prior_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            policy_path = Path(directory) / "policy.json"
            evidence_path = Path(directory) / "evidence.json"
            state_path = Path(directory) / "state.json"
            policy_path.write_text(json.dumps(valid_synthetic_policy()), encoding="utf-8")
            evidence_path.write_text(json.dumps(evidence()), encoding="utf-8")
            state_path.write_text(
                json.dumps({"private_secret": "DONT-ECHO-THIS"}), encoding="utf-8"
            )
            error = io.StringIO()
            with (
                patch(
                    "sys.argv",
                    [
                        "backup_alert_lifecycle.py",
                        str(policy_path),
                        str(evidence_path),
                        str(state_path),
                    ],
                ),
                redirect_stderr(error),
            ):
                result = main()
            self.assertEqual(result, 2)
            self.assertNotIn("DONT-ECHO-THIS", error.getvalue())


if __name__ == "__main__":
    unittest.main()
