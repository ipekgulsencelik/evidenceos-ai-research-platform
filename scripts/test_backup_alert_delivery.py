"""Isolated SQLite delivery-lease concurrency and failure-path tests."""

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

from backup_alert_delivery import SQLiteOutboxDelivery
from backup_alert_sqlite_journal import SQLiteAlertJournal
from test_backup_alert_lifecycle import blocked_policy
from test_backup_recovery_evidence import NOW, evidence


def open_test_db(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(path), timeout=5, isolation_level=None)
    connection.execute("PRAGMA journal_mode=WAL")
    return connection


def seed(conn: sqlite3.Connection) -> str:
    record = SQLiteAlertJournal(conn).evaluate(blocked_policy(), evidence(), now=NOW)
    return record["outbox_id"]


class DeliveryLeaseTests(unittest.TestCase):
    def test_claim_then_explicit_delivery_survives_reopen(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.sqlite"
            with closing(open_test_db(path)) as conn:
                event_id = seed(conn)
                delivery = SQLiteOutboxDelivery(conn)
                claim = delivery.claim(now=NOW)
                self.assertEqual(claim["idempotency_key"], event_id)
                self.assertEqual(claim["attempt"], 1)
                self.assertEqual(claim["candidate"]["action"], "raise")
                self.assertIsNone(delivery.claim(now=NOW))
            with closing(open_test_db(path)) as conn:
                delivery = SQLiteOutboxDelivery(conn)
                self.assertTrue(
                    delivery.delivered(
                        event_id, claim["lease_token"], now=NOW + timedelta(seconds=1)
                    )
                )
                self.assertFalse(
                    delivery.delivered(
                        event_id, claim["lease_token"], now=NOW + timedelta(seconds=2)
                    )
                )
                self.assertEqual(delivery.counts()["delivered"], 1)
                self.assertIsNone(delivery.claim(now=NOW + timedelta(minutes=5)))
                self.assertEqual(SQLiteAlertJournal(conn).pending(), [])

    def test_two_workers_get_only_one_claim_on_shared_db(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.sqlite"
            with closing(open_test_db(path)) as conn:
                seed(conn)
                SQLiteOutboxDelivery(conn)
            barrier = Barrier(2)

            def contender() -> dict[str, object] | None:
                with closing(open_test_db(path)) as conn:
                    delivery = SQLiteOutboxDelivery(conn)
                    barrier.wait(timeout=10)
                    return delivery.claim(now=NOW)

            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(contender) for _ in range(2)]
                claims = [future.result(timeout=15) for future in futures]
            self.assertEqual(sum(c is not None for c in claims), 1)
            with closing(open_test_db(path)) as conn:
                self.assertEqual(SQLiteOutboxDelivery(conn).counts()["leased"], 1)

    def test_expired_lease_reclaimed_with_fencing(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.sqlite"
            with closing(open_test_db(path)) as conn:
                event_id = seed(conn)
                delivery = SQLiteOutboxDelivery(conn, lease_seconds=10)
                first = delivery.claim(now=NOW)
                second = delivery.claim(now=NOW + timedelta(seconds=11))
                self.assertEqual(second["idempotency_key"], event_id)
                self.assertEqual(second["attempt"], 2)
                self.assertNotEqual(first["lease_token"], second["lease_token"])
                self.assertFalse(
                    delivery.delivered(
                        event_id, first["lease_token"], now=NOW + timedelta(seconds=12)
                    )
                )
                self.assertEqual(
                    delivery.failed(
                        event_id,
                        first["lease_token"],
                        now=NOW + timedelta(seconds=12),
                        reason="transient",
                    ),
                    "stale_lease",
                )
                self.assertTrue(
                    delivery.delivered(
                        event_id, second["lease_token"], now=NOW + timedelta(seconds=12)
                    )
                )
                self.assertEqual(delivery.counts()["delivered"], 1)

    def test_exponential_backoff_and_terminal_dead_letter(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.sqlite"
            with closing(open_test_db(path)) as conn:
                event_id = seed(conn)
                delivery = SQLiteOutboxDelivery(
                    conn, lease_seconds=20, max_attempts=3, retry_seconds=10
                )
                first = delivery.claim(now=NOW)
                self.assertEqual(
                    delivery.failed(
                        event_id, first["lease_token"], now=NOW, reason="rate_limited"
                    ),
                    "retry",
                )
                self.assertIsNone(delivery.claim(now=NOW + timedelta(seconds=9)))
                second = delivery.claim(now=NOW + timedelta(seconds=10))
                self.assertEqual(second["attempt"], 2)
                self.assertEqual(
                    delivery.failed(
                        event_id,
                        second["lease_token"],
                        now=NOW + timedelta(seconds=10),
                        reason="provider_unavailable",
                    ),
                    "retry",
                )
                self.assertIsNone(delivery.claim(now=NOW + timedelta(seconds=29)))
                third = delivery.claim(now=NOW + timedelta(seconds=30))
                self.assertEqual(third["attempt"], 3)
                self.assertEqual(
                    delivery.failed(
                        event_id,
                        third["lease_token"],
                        now=NOW + timedelta(seconds=31),
                        reason="transient",
                    ),
                    "dead",
                )
                self.assertIsNone(delivery.claim(now=NOW + timedelta(days=1)))
                self.assertEqual(delivery.counts()["dead"], 1)
                self.assertEqual(delivery.counts()["retry"], 0)
                # Dead letters remain unacknowledged for manual review.
                self.assertEqual(len(SQLiteAlertJournal(conn).pending()), 1)

    def test_expired_final_lease_becomes_dead_letter(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.sqlite"
            with closing(open_test_db(path)) as conn:
                seed(conn)
                delivery = SQLiteOutboxDelivery(conn, lease_seconds=10, max_attempts=1)
                claim = delivery.claim(now=NOW)
                self.assertEqual(claim["attempt"], 1)
                self.assertIsNone(delivery.claim(now=NOW + timedelta(seconds=11)))
                self.assertEqual(delivery.counts()["dead"], 1)

    def test_permanent_failure_goes_dead_without_retrying(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.sqlite"
            with closing(open_test_db(path)) as conn:
                event_id = seed(conn)
                delivery = SQLiteOutboxDelivery(conn)
                claim = delivery.claim(now=NOW)
                self.assertEqual(
                    delivery.failed(
                        event_id, claim["lease_token"], now=NOW, reason="permanent"
                    ),
                    "dead",
                )
                self.assertIsNone(delivery.claim(now=NOW + timedelta(days=1)))

    def test_corrupt_candidate_fails_without_lease_or_secret_echo(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.sqlite"
            with closing(open_test_db(path)) as conn:
                event_id = seed(conn)
                delivery = SQLiteOutboxDelivery(conn)
                conn.execute(
                    "UPDATE backup_alert_outbox SET payload_json=? WHERE event_id=?",
                    (json.dumps({"secret": "PASSWORD-MUST-NOT-LEAK"}), event_id),
                )
                with self.assertRaises(ValueError) as caught:
                    delivery.claim(now=NOW)
                self.assertNotIn("PASSWORD-MUST-NOT-LEAK", str(caught.exception))
                self.assertEqual(delivery.counts()["leased"], 0)
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM backup_alert_delivery"
                    ).fetchone()[0],
                    0,
                )

    def test_invalid_credentials_failure_codes_policy_and_clocks(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(open_test_db(Path(folder) / "synthetic.sqlite")) as conn:
                event_id = seed(conn)
                delivery = SQLiteOutboxDelivery(conn)
                claim = delivery.claim(now=NOW)
                for bad in ("token=SECRET", "", "private_network_error"):
                    with self.assertRaises(ValueError):
                        delivery.failed(
                            event_id, claim["lease_token"], now=NOW, reason=bad
                        )
                for bad_token in ("../x", "NOT_HEX", "", "Z" * 32):
                    with self.assertRaises(ValueError):
                        delivery.delivered(event_id, bad_token, now=NOW)
                with self.assertRaises(ValueError):
                    delivery.claim(now=NOW.replace(tzinfo=None))
                with self.assertRaises(ValueError):
                    SQLiteOutboxDelivery(conn, max_attempts=0)
                with self.assertRaises(ValueError):
                    SQLiteOutboxDelivery(conn, lease_seconds=True)


if __name__ == "__main__":
    unittest.main()
