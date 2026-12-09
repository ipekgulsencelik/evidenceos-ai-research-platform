"""Offline contract for the disposable recovery drill; no database or Docker.

The Docker drill verifies a restore with a schema-wide integrity manifest.
That proof is only as wide as its fixtures: a table without synthetic rows
is "verified" vacuously (and the drill refuses it at run time). These tests
fail earlier, in the quality job, when a migration adds a table that the
fixtures do not populate, and keep the manifest strictly read-only.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "apps" / "api" / "migrations" / "versions"
DRILL_DIR = ROOT / "scripts" / "backup_drill"
FIXTURES = DRILL_DIR / "synthetic_fixtures.sql"
MANIFEST = DRILL_DIR / "integrity_manifest.sql"
DRILL = ROOT / "scripts" / "drill_disposable_postgres_backup.sh"


def _sql_without_comments(path: Path) -> str:
    return "\n".join(line.split("--", 1)[0] for line in path.read_text("utf-8").splitlines())


def migration_tables() -> set[str]:
    created: set[str] = set()
    dropped: set[str] = set()
    for path in sorted(MIGRATIONS.glob("*.py")):
        text = path.read_text("utf-8")
        upgrade = text.split("def downgrade", 1)[0]
        created |= set(re.findall(r'create_table\(\s*"(\w+)"', upgrade))
        dropped |= set(re.findall(r'drop_table\(\s*"(\w+)"', upgrade))
    return created - dropped


def fixture_tables() -> set[str]:
    return set(re.findall(r"\bINSERT\s+INTO\s+(\w+)", _sql_without_comments(FIXTURES), re.I))


class BackupDrillContractTest(unittest.TestCase):
    def test_every_migrated_table_has_synthetic_fixture_rows(self) -> None:
        tables = migration_tables()
        self.assertGreaterEqual(len(tables), 9)
        missing = tables - fixture_tables()
        self.assertFalse(missing, f"add synthetic drill fixtures for: {sorted(missing)}")
        unknown = fixture_tables() - tables
        self.assertFalse(unknown, f"fixtures insert into unknown tables: {sorted(unknown)}")

    def test_fixtures_are_deterministic_and_transactional(self) -> None:
        sql = _sql_without_comments(FIXTURES)
        volatile_calls = ("now(", "current_timestamp", "random(", "gen_random_uuid", "clock_")
        for volatile in volatile_calls:
            self.assertNotIn(volatile, sql.lower(), "fixtures must be fixed for a stable manifest")
        statements = [s.strip() for s in sql.split(";") if s.strip()]
        self.assertEqual(statements[0].upper(), "BEGIN")
        self.assertEqual(statements[-1].upper(), "COMMIT")
        for statement in statements[1:-1]:
            self.assertRegex(statement, r"(?is)^INSERT\s+INTO\s+\w+\s*\(")

    def test_manifest_is_read_only(self) -> None:
        sql = _sql_without_comments(MANIFEST)
        statements = [s.strip() for s in sql.split(";") if s.strip()]
        self.assertGreaterEqual(len(statements), 4)
        for statement in statements:
            self.assertRegex(statement, r"(?i)^SELECT\b")
        forbidden = r"(?i)\b(INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|TRUNCATE|GRANT|COPY)\b"
        # format() targets are only ever SELECT count/md5 queries.
        self.assertIsNone(re.search(forbidden, sql))

    def test_manifest_covers_rows_content_constraints_and_indexes(self) -> None:
        sql = MANIFEST.read_text("utf-8")
        for key in ("'table|'", "'constraints|'", "'indexes|'", "'unvalidated_constraints|'"):
            self.assertIn(key, sql)
        self.assertIn("count(*)", sql)
        self.assertIn("md5(coalesce(string_agg(t::text", sql)

    def test_drill_keeps_safety_gates_and_uses_the_manifest(self) -> None:
        script = DRILL.read_text("utf-8")
        for required in (
            '"${GITHUB_ACTIONS:-}" != "true"',
            '"${EVIDENCEOS_DRILL_CONFIRM:-}" != "isolated-synthetic-only"',
            "EVIDENCEOS_DATABASE_URL",
            "--internal",
            "trap cleanup EXIT",
            "backup_drill",
            'manifest "$source"',
            'manifest "$target"',
            "empty_tables",
            "Failed closed-check: a modified restored value was not detected.",
            "Failed closed-check: a missing restored row was not detected.",
            "Failed closed-check: restored CHECK, FOREIGN KEY or PRIMARY KEY not enforced.",
        ):
            self.assertIn(required, script)
        self.assertNotRegex(script, r"(?m)^\s*set\s+-\w*x")
        # Mutations happen only on the restored disposable target.
        for line in script.splitlines():
            if re.search(r"\b(UPDATE|DELETE FROM|DROP SCHEMA)\b", line):
                self.assertNotIn('"$source"', line)


if __name__ == "__main__":
    unittest.main()
