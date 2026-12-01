"""No-network acceptance tests for cloud provider decision preflight."""

from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from backup_provider_preflight import STACKS, main, validate_provider_decision
from test_backup_policy_contract import valid_synthetic_policy


def plan(provider: str = "aws") -> dict[str, object]:
    return {
        "schema_version": 1,
        "decision_status": "draft",
        "environment": "staging",
        "provider": provider,
        "region": "eu-central-1",
        "services": dict(STACKS[provider]),
        "owners": {
            "platform_owner": "PlatformTeam",
            "security_reviewer": "SecurityTeam",
            "data_custodian": "ResearchSteward",
        },
        "review": {
            "budget_currency": "TRY",
            "monthly_budget_ceiling": 1000,
            "residency_review_ticket": "SecurityReview001",
            "provider_decision_ticket": "ArchReview001",
        },
        "controls": {
            "private_postgres_endpoint": True,
            "separate_backup_failure_domain": True,
            "immutable_copy_separate_from_pitr": True,
            "independent_restore_principal": True,
            "independent_kms_recovery": True,
            "least_privilege_observer": True,
            "synthetic_staging_first": True,
            "separate_restore_target": True,
            "alert_delivery_acceptance_required": True,
            "pitr_restore_rehearsal_required": True,
        },
    }


class ProviderPreflightTests(unittest.TestCase):
    def test_accepted_declarations_for_all_three_reference_stacks(self) -> None:
        for provider in STACKS:
            with self.subTest(provider=provider):
                self.assertEqual(validate_provider_decision(valid_synthetic_policy(), plan(provider)), [])

    def test_invalid_policy_blocks_regardless_of_declaration(self) -> None:
        policy = valid_synthetic_policy()
        policy["storage"]["immutable"] = False
        self.assertEqual(validate_provider_decision(policy, plan()), ["policy.invalid"])

    def test_unselected_or_mixed_stack_is_rejected(self) -> None:
        proposal = plan()
        proposal["provider"] = "UNSELECTED"
        self.assertIn("plan.provider", validate_provider_decision(valid_synthetic_policy(), proposal))
        proposal = plan()
        proposal["services"]["postgres"] = STACKS["gcp"]["postgres"]
        self.assertIn("plan.services.postgres", validate_provider_decision(valid_synthetic_policy(), proposal))

    def test_staging_guard_and_proposal_only(self) -> None:
        proposal = plan()
        proposal["environment"] = "production"
        proposal["decision_status"] = "approved"
        reasons = validate_provider_decision(valid_synthetic_policy(), proposal)
        self.assertIn("plan.environment", reasons)
        self.assertIn("plan.decision_status", reasons)

    def test_required_independent_backup_recovery_controls(self) -> None:
        proposal = plan()
        proposal["controls"]["immutable_copy_separate_from_pitr"] = False
        proposal["controls"]["independent_kms_recovery"] = False
        reasons = validate_provider_decision(valid_synthetic_policy(), proposal)
        self.assertIn("plan.controls.immutable_copy_separate_from_pitr", reasons)
        self.assertIn("plan.controls.independent_kms_recovery", reasons)

    def test_no_fake_owners_budget_or_review_records(self) -> None:
        proposal = plan()
        proposal["owners"]["security_reviewer"] = "PlatformTeam"
        proposal["owners"]["data_custodian"] = "PlatformTeam"
        proposal["review"]["monthly_budget_ceiling"] = True
        proposal["review"]["residency_review_ticket"] = "UNASSIGNED"
        reasons = validate_provider_decision(valid_synthetic_policy(), proposal)
        self.assertIn("plan.owners.separation_of_duties", reasons)
        self.assertIn("plan.review.monthly_budget_ceiling", reasons)
        self.assertIn("plan.review.residency_review_ticket", reasons)

    def test_unknown_and_secret_bearing_input_never_appears_in_errors(self) -> None:
        proposal = plan()
        proposal["password=PRIVATE-CREDENTIAL"] = "TOP-SECRET"
        proposal["review"]["api_key"] = "OTHER-SECRET"
        errors = validate_provider_decision(valid_synthetic_policy(), proposal)
        self.assertIn("plan.unknown_fields", errors)
        self.assertIn("plan.review.unknown_fields", errors)
        self.assertNotIn("SECRET", repr(errors))
        self.assertNotIn("CREDENTIAL", repr(errors))

    def test_missing_objects_and_types_fail_closed(self) -> None:
        proposal = plan()
        proposal.pop("review")
        proposal["owners"] = None
        proposal["services"] = []
        proposal["region"] = None
        reasons = validate_provider_decision(valid_synthetic_policy(), proposal)
        for expected in (
            "plan.missing_fields", "plan.review.not_object",
            "plan.owners.not_object", "plan.services.not_object",
            "plan.region",
        ):
            self.assertIn(expected, reasons)

    def test_no_mutation(self) -> None:
        proposal = plan()
        baseline = copy.deepcopy(proposal)
        self.assertEqual(validate_provider_decision(valid_synthetic_policy(), proposal), [])
        self.assertEqual(proposal, baseline)

    def test_cli_complete_draft_still_explicitly_denies_deployment(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            policy_path = Path(directory) / "policy.json"
            plan_path = Path(directory) / "provider.json"
            policy_path.write_text(json.dumps(valid_synthetic_policy()), encoding="utf-8")
            plan_path.write_text(json.dumps(plan()), encoding="utf-8")
            output = io.StringIO()
            with patch("sys.argv", ["backup_provider_preflight.py", str(policy_path), str(plan_path)]):
                with redirect_stdout(output):
                    code = main()
            self.assertEqual(code, 0)
            parsed = json.loads(output.getvalue())
            self.assertEqual(parsed["status"], "declaration_consistent_unattested")
            self.assertIs(parsed["deployment_authorized"], False)

    def test_cli_invalid_example_and_duplicate_keys_fail(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            policy_path = Path(directory) / "policy.json"
            plan_path = Path(directory) / "provider.json"
            policy_path.write_text(json.dumps(valid_synthetic_policy()), encoding="utf-8")
            proposal = plan()
            proposal["provider"] = "UNSELECTED"
            plan_path.write_text(json.dumps(proposal), encoding="utf-8")
            output = io.StringIO()
            with patch("sys.argv", ["backup_provider_preflight.py", str(policy_path), str(plan_path)]):
                with redirect_stdout(output):
                    code = main()
            self.assertEqual(code, 1)
            parsed = json.loads(output.getvalue())
            self.assertIs(parsed["deployment_authorized"], False)
            self.assertIn("plan.provider", parsed["errors"])
            plan_path.write_text('{"provider":"aws","provider":"gcp"}', encoding="utf-8")
            with patch("sys.argv", ["backup_provider_preflight.py", str(policy_path), str(plan_path)]):
                with patch("sys.stderr", new_callable=io.StringIO) as err:
                    code = main()
            self.assertEqual(code, 2)
            self.assertNotIn("aws", err.getvalue())


if __name__ == "__main__":
    unittest.main()
