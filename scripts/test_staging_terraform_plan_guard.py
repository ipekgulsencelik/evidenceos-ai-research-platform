"""No-cloud acceptance tests for Terraform saved-plan staging guard."""

from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from staging_terraform_plan_guard import PROVIDER_RESOURCES, main, scan_staging_plan
from test_backup_policy_contract import valid_synthetic_policy
from test_backup_provider_preflight import plan as selected_plan


def fake_tf_plan(provider: str = "aws") -> dict[str, object]:
    selected = PROVIDER_RESOURCES[provider]
    if provider == "aws":
        after: dict[str, object] = {
            "deletion_protection": True,
            "publicly_accessible": False,
            "storage_encrypted": True,
            "backup_retention_period": 14,
            "tags": {"environment": "staging"},
        }
    elif provider == "gcp":
        after = {
            "deletion_protection": True,
            "settings": [{
                "user_labels": {"environment": "staging"},
                "ip_configuration": [{"ipv4_enabled": False}],
                "backup_configuration": [{
                    "enabled": True, "point_in_time_recovery_enabled": True,
                }],
            }],
        }
    else:
        after = {
            "deletion_protection": True,
            "public_network_access_enabled": False,
            "backup_retention_days": 14,
            "tags": {"environment": "staging"},
        }
    return {
        "format_version": "1.2",
        "terraform_version": "1.11.0",
        "resource_drift": [],
        "output_changes": {},
        "resource_changes": [{
            "address": "module.staging.main",
            "mode": "managed",
            "type": selected["database"],
            "provider_name": selected["provider"],
            "change": {
                "actions": ["create"],
                "before": None,
                "after": after,
                "after_unknown": {"id": True},
            },
        }],
    }


def scan(tfplan: object, provider: str = "aws") -> list[str]:
    return scan_staging_plan(valid_synthetic_policy(), selected_plan(provider), tfplan)


class StagingTerraformPlanTests(unittest.TestCase):
    def test_all_reference_postgres_services_safe_synthetic_create_only(self) -> None:
        for provider in PROVIDER_RESOURCES:
            with self.subTest(provider=provider):
                self.assertEqual(scan(fake_tf_plan(provider), provider), [])

    def test_decision_required_even_for_safe_looking_plan(self) -> None:
        chosen = selected_plan()
        chosen["provider"] = "UNSELECTED"
        self.assertEqual(
            scan_staging_plan(valid_synthetic_policy(), chosen, fake_tf_plan()),
            ["decision.incomplete"],
        )

    def test_delete_update_replace_and_import_are_refused(self) -> None:
        for actions in (
            ["delete"], ["update"], ["create", "delete"], ["delete", "create"], ["no-op"],
        ):
            with self.subTest(actions=actions):
                payload = fake_tf_plan()
                payload["resource_changes"][0]["change"]["actions"] = actions
                self.assertIn(
                    "plan.resource_changes[0].unsafe_actions", scan(payload),
                )
        payload = fake_tf_plan()
        payload["resource_changes"][0]["change"]["importing"] = {"id": "existing"}
        self.assertIn("plan.resource_changes[0].import_or_replace", scan(payload))

    def test_wrong_cloud_provider_is_refused(self) -> None:
        payload = fake_tf_plan()
        payload["resource_changes"][0]["provider_name"] = PROVIDER_RESOURCES["gcp"]["provider"]
        self.assertIn("plan.resource_changes[0].provider", scan(payload))
        payload = fake_tf_plan()
        payload["resource_changes"][0]["type"] = "null_resource"
        reasons = scan(payload)
        self.assertIn("plan.resource_changes[0].resource_type", reasons)
        self.assertIn("plan.managed_postgres_count", reasons)

    def test_world_open_cidr_and_public_endpoint_denied(self) -> None:
        payload = fake_tf_plan()
        payload["resource_changes"][0]["change"]["after"]["ingress"] = [
            {"cidr_blocks": ["0.0.0.0/0", "::/0"]}
        ]
        self.assertIn("plan.resource_changes[0].world_open_cidr", scan(payload))
        payload = fake_tf_plan()
        payload["resource_changes"][0]["change"]["after"]["publicly_accessible"] = True
        self.assertIn("plan.database.publicly_accessible", scan(payload))

    def test_missing_postgres_safety_flags_and_tags_denied(self) -> None:
        for field, invalid in (
            ("deletion_protection", False),
            ("storage_encrypted", False),
            ("backup_retention_period", 0),
            ("publicly_accessible", True),
            ("tags", {"environment": "production"}),
        ):
            with self.subTest(field=field):
                payload = fake_tf_plan()
                payload["resource_changes"][0]["change"]["after"][field] = invalid
                self.assertTrue(scan(payload))

    def test_gcp_and_azure_private_backup_controls_enforced(self) -> None:
        gcp = fake_tf_plan("gcp")
        gcp["resource_changes"][0]["change"]["after"]["settings"][0][
            "ip_configuration"
        ][0]["ipv4_enabled"] = True
        self.assertIn("plan.database.private_network", scan(gcp, "gcp"))
        gcp = fake_tf_plan("gcp")
        gcp["resource_changes"][0]["change"]["after"]["settings"][0][
            "backup_configuration"
        ][0]["point_in_time_recovery_enabled"] = False
        self.assertIn("plan.database.pitr", scan(gcp, "gcp"))
        azure = fake_tf_plan("azure")
        azure["resource_changes"][0]["change"]["after"]["public_network_access_enabled"] = True
        self.assertIn(
            "plan.database.public_network_access_enabled", scan(azure, "azure")
        )

    def test_unknown_security_field_rejected(self) -> None:
        payload = fake_tf_plan()
        payload["resource_changes"][0]["change"]["after_unknown"] = {
            "publicly_accessible": True
        }
        self.assertIn("plan.database.unknown_security_field", scan(payload))
        self.assertIn(
            "plan.resource_changes[0].unknown_public_endpoint", scan(payload)
        )

    def test_drift_changed_outputs_and_deferred_actions_denied(self) -> None:
        for field, value, code in (
            ("resource_drift", [{"change": {"actions": ["delete"]}}], "plan.drift_detected"),
            ("output_changes", {"endpoint": {"change": {"actions": ["create"]}}}, "plan.output_changes"),
            ("deferred_changes", [{"reason": "unknown"}], "plan.deferred_changes"),
        ):
            with self.subTest(field=field):
                payload = fake_tf_plan()
                payload[field] = value
                self.assertIn(code, scan(payload))

    def test_plan_without_database_or_missing_resource_actions_denied(self) -> None:
        payload = fake_tf_plan()
        payload["resource_changes"] = []
        self.assertIn("plan.resource_changes", scan(payload))
        payload = fake_tf_plan()
        payload["resource_changes"][0]["change"] = {}
        self.assertIn("plan.resource_changes[0].unsafe_actions", scan(payload))

    def test_resource_attributes_with_credentials_are_rejected_without_echo(self) -> None:
        payload = fake_tf_plan()
        payload["resource_changes"][0]["change"]["after"]["password"] = "ABSOLUTE_SECRET"
        codes = scan(payload)
        self.assertIn("plan.resource_changes[0].credential_fields", codes)
        self.assertNotIn("ABSOLUTE_SECRET", repr(codes))

    def test_validation_does_not_mutate_inputs(self) -> None:
        payload = fake_tf_plan()
        original = copy.deepcopy(payload)
        self.assertEqual(scan(payload), [])
        self.assertEqual(payload, original)

    def test_cli_declared_safe_does_not_authorize_deployment(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            policy_path, choice_path, plan_path = (root / name for name in (
                "recovery.json", "decision.json", "plan.json"
            ))
            policy_path.write_text(json.dumps(valid_synthetic_policy()), encoding="utf-8")
            choice_path.write_text(json.dumps(selected_plan()), encoding="utf-8")
            plan_path.write_text(json.dumps(fake_tf_plan()), encoding="utf-8")
            stdout = io.StringIO()
            with (
                patch("sys.argv", ["staging_terraform_plan_guard.py", str(policy_path), str(choice_path), str(plan_path)]),
                redirect_stdout(stdout),
            ):
                result = main()
            self.assertEqual(result, 0)
            record = json.loads(stdout.getvalue())
            self.assertIs(record["deployment_authorized"], False)
            self.assertEqual(record["status"], "synthetic_plan_checks_consistent_unattested")

    def test_cli_duplicate_keys_and_oversized_file_denied(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            policy_path, choice_path, plan_path = (root / name for name in (
                "policy.json", "decision.json", "plan.json"
            ))
            policy_path.write_text(json.dumps(valid_synthetic_policy()), encoding="utf-8")
            choice_path.write_text(json.dumps(selected_plan()), encoding="utf-8")
            for content in ('{"format_version":"1.2","format_version":"1.2"}',
                            '{"secret":"PRIVATE"}' + " " * (2 * 1024 * 1024)):
                plan_path.write_text(content, encoding="utf-8")
                error = io.StringIO()
                with (
                    patch("sys.argv", ["staging_terraform_plan_guard.py", str(policy_path), str(choice_path), str(plan_path)]),
                    redirect_stderr(error),
                ):
                    result = main()
                self.assertEqual(result, 2)
                self.assertNotIn("PRIVATE", error.getvalue())


if __name__ == "__main__":
    unittest.main()
