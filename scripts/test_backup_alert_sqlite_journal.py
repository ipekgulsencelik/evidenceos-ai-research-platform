"""Synthetic SQLite durability, concurrency and outbox safety regression."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from threading import Barrier

from backup_alert_sqlite_journal import SQLiteAlertJournal
from test_backup_alert_lifecycle import blocked_policy
from test_backup_recovery_evidence import NOW, evidence
from test_backup_policy_contract import valid_synthetic_policy


def connect(path: Path) -> sqlite3.Connection:
    # Dedicated, temporary synthetic database, never an app/production DSN.
    connection = sqlite3.connect(str(path), timeout=5, isolation_level=None)
    connection.execute("PRAGMA journal_mode=WAL")
    return connection


class SQLiteAlertJournalTests(unittest.TestCase):
    def test_state_survives_restart_and_duplicate_failures_do_not_queue(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "isolated.sqlite"
            with closing(connect(path)) as conn:
                journal = SQLiteAlertJournal(conn)
                first = journal.evaluate(blocked_policy(), evidence(), now=NOW)
                self.assertEqual(first["lifecycle"]["action"], "raise")
                self.assertEqual(len(journal.pending()), 1)
                self.assertEqual(
                    journal.pending()[0]["idempotency_key"], first["outbox_id"]
                )

            with closing(connect(path)) as conn:
                journal = SQLiteAlertJournal(conn)
                second = journal.evaluate(
                    blocked_policy(), evidence(), now=NOW + timedelta(minutes=5)
                )
                self.assertEqual(second["lifecycle"]["action"], "suppress")
                self.assertIsNone(second["outbox_id"])
                self.assertEqual(len(journal.pending()), 1)

                escalation = journal.evaluate(
                    blocked_policy(), evidence(), now=NOW + timedelta(minutes=30)
                )
                self.assertEqual(escalation["lifecycle"]["action"], "escalate")
                self.assertEqual(len(journal.pending()), 2)
                self.assertTrue(journal.acknowledge(first["outbox_id"]))
                self.assertFalse(journal.acknowledge(first["outbox_id"]))
                self.assertEqual(len(journal.pending()), 1)
                self.assertEqual(journal.pending()[0]["candidate"]["action"], "escalate")

    def test_concurrent_writers_serialize_to_one_new_event(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "isolated.sqlite"
            with closing(connect(path)) as conn:
                SQLiteAlertJournal(conn)
            barrier = Barrier(2)

            def check() -> str:
                with closing(connect(path)) as conn:
                    journal = SQLiteAlertJournal(conn)
                    barrier.wait(timeout=10)
                    result = journal.evaluate(blocked_policy(), evidence(), now=NOW)
                    return result["lifecycle"]["action"]

            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(check) for _ in range(2)]
                outcomes = sorted(future.result(timeout=15) for future in futures)
            self.assertEqual(outcomes, ["raise", "suppress"])
            with closing(connect(path)) as conn:
                self.assertEqual(len(SQLiteAlertJournal(conn).pending()), 1)

    def test_first_consistent_claim_never_queues_or_releases(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(connect(Path(directory) / "state.sqlite")) as conn:
                journal = SQLiteAlertJournal(conn)
                result = journal.evaluate(valid_synthetic_policy(), evidence(), now=NOW)
                self.assertEqual(result["lifecycle"]["action"], "no_alert")
                self.assertEqual(result["lifecycle"]["release_decision"], "block_release")
                self.assertEqual(journal.pending(), [])

    def test_recovery_candidate_is_queued_but_never_auto_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(connect(Path(directory) / "state.sqlite")) as conn:
                journal = SQLiteAlertJournal(conn)
                broken = evidence()
                broken["restore"]["audit_verified"] = False
                first = journal.evaluate(valid_synthetic_policy(), broken, now=NOW)
                self.assertEqual(first["lifecycle"]["action"], "raise")

                candidate = journal.evaluate(
                    valid_synthetic_policy(),
                    evidence(),
                    now=NOW + timedelta(minutes=1),
                )
                self.assertEqual(candidate["lifecycle"]["action"], "recovery_candidate")
                self.assertEqual(candidate["lifecycle"]["release_decision"], "block_release")
                pending = journal.pending()
                self.assertEqual([p["candidate"]["action"] for p in pending], [
                    "raise", "recovery_candidate"
                ])
                self.assertEqual(pending[1]["candidate"]["reason_codes"], [])
                self.assertEqual(pending[1]["candidate"]["families"], [])

                holding = journal.evaluate(
                    valid_synthetic_policy(),
                    evidence(),
                    now=NOW + timedelta(minutes=2),
                )
                self.assertEqual(holding["lifecycle"]["action"], "hold_recovery")
                self.assertIsNone(holding["outbox_id"])
                self.assertEqual(len(journal.pending()), 2)

    def test_outbox_failure_rolls_back_state_update_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(connect(Path(directory) / "state.sqlite")) as conn:
                journal = SQLiteAlertJournal(conn)
                conn.execute(
                    """CREATE TRIGGER reject_synthetic_outbox
                       BEFORE INSERT ON backup_alert_outbox
                       BEGIN SELECT RAISE(ABORT,'synthetic failure'); END"""
                )
                with self.assertRaises(sqlite3.IntegrityError):
                    journal.evaluate(blocked_policy(), evidence(), now=NOW)
                self.assertIsNone(
                    conn.execute("SELECT state_json FROM backup_alert_state").fetchone()
                )
                self.assertEqual(journal.pending(), [])
                conn.execute("DROP TRIGGER reject_synthetic_outbox")
                result = journal.evaluate(blocked_policy(), evidence(), now=NOW)
                self.assertEqual(result["lifecycle"]["action"], "raise")

    def test_unknown_state_fields_or_corrupt_outbox_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(connect(Path(directory) / "state.sqlite")) as conn:
                journal = SQLiteAlertJournal(conn)
                conn.execute(
                    "INSERT INTO backup_alert_state(singleton,state_json) VALUES(1,?)",
                    (json.dumps({"private_password": "DO-NOT-PRINT-SECRET"}),),
                )
                with self.assertRaises(ValueError) as caught:
                    journal.evaluate(blocked_policy(), evidence(), now=NOW)
                self.assertNotIn("DO-NOT-PRINT-SECRET", str(caught.exception))
                conn.execute("DELETE FROM backup_alert_state")
                conn.execute(
                    "INSERT INTO backup_alert_outbox(event_id,payload_json) VALUES(?,?)",
                    ("a" * 32, '{"private_password":"DO-NOT-PRINT-SECRET"}'),
                )
                with self.assertRaises(ValueError) as caught:
                    journal.pending()
                self.assertNotIn("DO-NOT-PRINT-SECRET", str(caught.exception))

    def test_no_secrets_saved_from_untrusted_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(connect(Path(directory) / "state.sqlite")) as conn:
                journal = SQLiteAlertJournal(conn)
                observation = evidence()
                observation["Authorization=SECRET_TOKEN"] = "Bearer MORE_SECRETS"
                report = journal.evaluate(valid_synthetic_policy(), observation, now=NOW)
                self.assertEqual(report["lifecycle"]["action"], "raise")
                self.assertEqual(journal.pending()[0]["candidate"]["reason_codes"], [
                    "evidence.unknown_fields"
                ])
                rows = conn.execute(
                    "SELECT state_json FROM backup_alert_state"
                ).fetchall() + conn.execute(
                    "SELECT payload_json FROM backup_alert_outbox"
                ).fetchall()
                stored_text = repr(rows)
                self.assertNotIn("SECRET_TOKEN", stored_text)
                self.assertNotIn("MORE_SECRETS", stored_text)

    def test_bad_ack_id_or_pending_limits_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with closing(connect(Path(directory) / "state.sqlite")) as conn:
                journal = SQLiteAlertJournal(conn)
                for value in ("private", "a" * 100, "../outbox", ""):
                    with self.assertRaises(ValueError):
                        journal.acknowledge(value)
                for value in (0, 101, True, "10"):
                    with self.assertRaises(ValueError):
                        journal.pending(limit=value)


if __name__ == "__main__":
    unittest.main()
