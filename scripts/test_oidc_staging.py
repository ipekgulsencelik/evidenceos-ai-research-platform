"""No-network tests for the disposable OIDC staging generator and isolation."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import prepare_oidc_staging as generator
import configure_oidc_staging_logout as logout_config
import run_local_oidc_e2e as local_e2e


ROOT = Path(__file__).resolve().parent.parent


class IsolatedOidcStagingTests(unittest.TestCase):
    def test_generated_realm_is_confidential_and_api_audience_is_distinct(self):
        realm = generator.realm_config("client-test-secret", "owner-test-secret", "member-test-secret")
        self.assertEqual(realm["realm"], "evidenceos-staging")
        self.assertEqual(realm["sslRequired"], "external")
        self.assertEqual(len(realm["users"]), 2)
        self.assertEqual({u["username"] for u in realm["users"]}, {"e2e-owner", "e2e-member"})
        self.assertEqual(
            {u["credentials"][0]["value"] for u in realm["users"]},
            {"owner-test-secret", "member-test-secret"},
        )
        self.assertTrue(all(not u["credentials"][0]["temporary"] for u in realm["users"]))
        clients = {c["clientId"]: c for c in realm["clients"]}
        self.assertIn("evidenceos-web-staging", clients)
        self.assertIn("evidenceos-api-staging", clients)
        web = clients["evidenceos-web-staging"]
        self.assertFalse(web["publicClient"])
        self.assertFalse(web["directAccessGrantsEnabled"])
        self.assertEqual(web["secret"], "client-test-secret")
        self.assertEqual(web["redirectUris"], ["http://127.0.0.1:3101/auth/callback"])
        self.assertEqual(
            web["attributes"]["post.logout.redirect.uris"],
            "http://127.0.0.1:3101/signed-out",
        )
        self.assertEqual(
            web["protocolMappers"][0]["config"]["included.custom.audience"],
            "evidenceos-api-staging",
        )
        self.assertEqual(
            web["protocolMappers"][0]["config"]["id.token.claim"], "false"
        )

    def test_logout_registration_preserves_existing_keycloak_client(self):
        client = {
            "id": "staging-id-123",
            "clientId": "evidenceos-web-staging",
            "protocol": "openid-connect",
            "publicClient": False,
            "redirectUris": ["http://127.0.0.1:3101/auth/callback"],
            "secret": "keep-this-existing-test-client-secret",
            "attributes": {"custom.setting": "preserve-me"},
        }
        result = logout_config.updated_client(client)
        self.assertEqual(
            result["attributes"]["post.logout.redirect.uris"],
            "http://127.0.0.1:3101/signed-out",
        )
        self.assertEqual(result["attributes"]["custom.setting"], "preserve-me")
        self.assertEqual(result["secret"], "keep-this-existing-test-client-secret")
        self.assertNotIn("post.logout.redirect.uris", client["attributes"])
        self.assertEqual(logout_config.updated_client(result), result)
        self.assertEqual(logout_config.ADMIN_BASE, "https://idp.localhost:8443")

    def test_logout_registration_refuses_other_users_clients_or_callbacks(self):
        from copy import deepcopy
        good = {
            "id": "staging-id-123", "clientId": "evidenceos-web-staging",
            "protocol": "openid-connect", "publicClient": False,
            "redirectUris": ["http://127.0.0.1:3101/auth/callback"],
        }
        for key, value in (
            ("clientId", "another-client"),
            ("publicClient", True),
            ("protocol", "saml"),
            ("redirectUris", ["https://other.example/auth/callback"]),
            ("id", ""),
        ):
            invalid = deepcopy(good)
            invalid[key] = value
            with self.assertRaises(ValueError):
                logout_config.updated_client(invalid)

    def test_staging_compose_is_namespaced_without_local_db_or_external_db_redis(self):
        config = (ROOT / "compose.oidc-staging.yaml").read_text(encoding="utf-8")
        self.assertIn("name: evidenceos-oidc-staging", config)
        self.assertIn("staging_postgres_data:", config)
        self.assertIn("127.0.0.1:3101:3000", config)
        self.assertIn("127.0.0.1:8101:8000", config)
        self.assertIn("127.0.0.1:8443:8443", config)
        self.assertIn("EVIDENCEOS_SECURITY_MODE: oidc", config)
        self.assertIn("EVIDENCEOS_APP_ENV: test", config)
        # The official Keycloak image on an exact 26.x release. Dependabot
        # refreshes the patch version, so do not pin the test to one of them.
        self.assertRegex(
            config,
            r"(?m)^    image: quay\.io/keycloak/keycloak:26\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)$",
        )
        # Keycloak's import checks the filename against the realm name.
        # Retain the existing *host* source so previously generated secrets
        # and TLS files remain valid after a simple git pull/recreate.
        expected_import_name = generator.realm_config("s", "a", "b")["realm"] + "-realm.json"
        self.assertIn(
            "./staging/runtime/evidenceos-realm.json:/opt/keycloak/data/import/"
            + expected_import_name + ":ro",
            config,
        )
        self.assertNotIn(
            "/opt/keycloak/data/import/evidenceos-realm.json:ro",
            config,
        )
        self.assertNotIn("postgres_data:", config.replace("staging_postgres_data:", ""))
        self.assertNotIn("0.0.0.0:", config)

    def test_existing_secret_file_refuses_overwrite_without_touching_it(self):
        with tempfile.TemporaryDirectory() as directory:
            env = Path(directory) / ".env.oidc-staging"
            env.write_text("preserve-local-test-secret", encoding="utf-8")
            with (
                patch.object(generator, "ENV_FILE", env),
                patch.object(generator, "RUNTIME", Path(directory) / "nonexistent"),
            ):
                self.assertEqual(generator.main(), 1)
            self.assertEqual(env.read_text(encoding="utf-8"), "preserve-local-test-secret")

    def test_generated_secret_files_are_created_owner_only(self):
        if os.name != "posix":
            self.skipTest("POSIX file modes")
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            ca_root = base / "ca"
            ca_root.mkdir()
            (ca_root / "rootCA.pem").write_text("synthetic-ca", encoding="utf-8")
            runtime = base / "runtime"
            env = base / ".env.oidc-staging"

            def fake_run(command, **kwargs):
                if command[1:] == ["-CAROOT"]:
                    return subprocess.CompletedProcess(command, 0, stdout=str(ca_root))
                (runtime / "idp.pem").write_text("synthetic-cert", encoding="utf-8")
                (runtime / "idp-key.pem").write_text("synthetic-key", encoding="utf-8")
                return subprocess.CompletedProcess(command, 0)

            previous = os.umask(0o022)
            try:
                with (
                    patch.object(generator, "ENV_FILE", env),
                    patch.object(generator, "RUNTIME", runtime),
                    patch.object(generator.shutil, "which", return_value="mkcert"),
                    patch.object(generator.subprocess, "run", side_effect=fake_run),
                    # Without the later chmod the files must already be private:
                    # the mode is set when they are created, with no readable window.
                    patch.object(generator.os, "chmod"),
                    redirect_stdout(io.StringIO()),
                ):
                    self.assertEqual(generator.main(), 0)
            finally:
                os.umask(previous)
            for path in (env, runtime / "evidenceos-realm.json"):
                with self.subTest(path=path.name):
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_local_e2e_launcher_never_lets_npx_install_packages(self):
        with tempfile.TemporaryDirectory() as directory:
            env = Path(directory) / ".env.oidc-staging"
            env.write_text(
                "EVIDENCEOS_E2E_ORIGIN=http://127.0.0.1:3101\n"
                "EVIDENCEOS_E2E_USER_A=a\nEVIDENCEOS_E2E_PASSWORD_A=synthetic-a\n"
                "EVIDENCEOS_E2E_USER_B=b\nEVIDENCEOS_E2E_PASSWORD_B=synthetic-b\n",
                encoding="utf-8",
            )
            with (
                patch.object(local_e2e, "ENV_FILE", env),
                patch.object(
                    local_e2e.subprocess, "run",
                    return_value=subprocess.CompletedProcess([], 0),
                ) as run,
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(local_e2e.main(), 0)
            command = run.call_args.args[0]
            self.assertEqual(command[1], "--no-install")
            self.assertEqual(run.call_args.kwargs["env"]["EVIDENCEOS_E2E_PASSWORD_A"], "synthetic-a")

    def test_local_primary_compose_and_dotenv_are_not_modified_by_generator(self):
        script = (ROOT / "scripts" / "prepare_oidc_staging.py").read_text(encoding="utf-8")
        self.assertNotIn('ROOT / ".env"', script)
        self.assertNotIn('ROOT / "compose.yaml"', script)
        self.assertIn('ROOT / ".env.oidc-staging"', script)
        ignored = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("staging/runtime/", ignored)


if __name__ == "__main__":
    unittest.main()
