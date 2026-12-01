"""Synthetic one-cycle alert worker regressions: never send real messages."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from threading import Barrier, Lock

from backup_alert_delivery import SQLiteOutboxDelivery
from backup_alert_delivery_worker import (
    AlertDeliveryWorker,
    DisabledTransport,
    TransportResult,
)
from backup_alert_sqlite_journal import SQLiteAlertJournal
from test_backup_alert_lifecycle import blocked_policy
from test_backup_recovery_evidence import NOW, evidence


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(str(path), timeout=5, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    return db


def seed(db: sqlite3.Connection) -> str:
    return SQLiteAlertJournal(db).evaluate(
        blocked_policy(), evidence(), now=NOW
    )["outbox_id"]


class FakeTransport:
    def __init__(self, result: object) -> None:
        self.result = result
        self.calls: list[tuple[str, Mapping[str, object]]] = []

    def submit(
        self, *, idempotency_key: str, candidate: Mapping[str, object]
    ) -> TransportResult:
        self.calls.append((idempotency_key, candidate))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result  # type: ignore[return-value]


class WorkerTests(unittest.TestCase):
    def test_successful_fake_receipt_only_acks_current_lease(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "synthetic.sqlite")) as db:
                event_id = seed(db)
                queue = SQLiteOutboxDelivery(db)
                fake = FakeTransport(TransportResult("confirmed"))
                worker = AlertDeliveryWorker(
                    queue, transport=fake, clock=lambda: NOW
                )
                self.assertEqual(worker.run_once(), "delivered")
                self.assertEqual(worker.run_once(), "idle")
                self.assertEqual(len(fake.calls), 1)
                self.assertEqual(fake.calls[0][0], event_id)
                self.assertEqual(fake.calls[0][1]["release_decision"], "block_release")
                self.assertEqual(fake.calls[0][1]["assurance"], "self_reported_untrusted")
                self.assertEqual(queue.counts()["delivered"], 1)
                self.assertEqual(SQLiteAlertJournal(db).pending(), [])

    def test_disabled_transport_never_confirms_a_message(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "synthetic.sqlite")) as db:
                seed(db)
                queue = SQLiteOutboxDelivery(db)
                worker = AlertDeliveryWorker(
                    queue, transport=DisabledTransport(), clock=lambda: NOW
                )
                self.assertEqual(worker.run_once(), "retry")
                self.assertEqual(queue.counts()["retry"], 1)
                self.assertEqual(len(SQLiteAlertJournal(db).pending()), 1)
                self.assertEqual(worker.run_once(), "idle")

    def test_transient_provider_errors_retry_and_permanent_goes_dead(self) -> None:
        for failure in ("transient", "rate_limited", "provider_unavailable", "permanent"):
            with self.subTest(failure=failure):
                with tempfile.TemporaryDirectory() as folder:
                    with closing(connect(Path(folder) / "isolated.sqlite")) as db:
                        seed(db)
                        queue = SQLiteOutboxDelivery(db)
                        fake = FakeTransport(TransportResult(failure))
                        result = AlertDeliveryWorker(
                            queue, transport=fake, clock=lambda: NOW
                        ).run_once()
                        self.assertEqual(result, "dead" if failure == "permanent" else "retry")
                        self.assertEqual(queue.counts()[result], 1)
                        self.assertEqual(len(SQLiteAlertJournal(db).pending()), 1)

    def test_exception_details_are_never_recorded_or_returned(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "isolated.sqlite")) as db:
                seed(db)
                queue = SQLiteOutboxDelivery(db)
                fake = FakeTransport(
                    RuntimeError("TOKEN=ABSOLUTE_SECRET QUERY=PRIVATE_RESEARCH")
                )
                result = AlertDeliveryWorker(
                    queue, transport=fake, clock=lambda: NOW
                ).run_once()
                self.assertEqual(result, "retry")
                persisted = db.execute(
                    "SELECT last_failure_code FROM backup_alert_delivery"
                ).fetchone()[0]
                self.assertEqual(persisted, "provider_unavailable")
                self.assertNotIn("ABSOLUTE_SECRET", str(result) + str(persisted))

    def test_unexpected_transport_value_is_not_delivery_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "isolated.sqlite")) as db:
                seed(db)
                queue = SQLiteOutboxDelivery(db)
                fake = FakeTransport("confirmed")
                self.assertEqual(
                    AlertDeliveryWorker(queue, transport=fake, clock=lambda: NOW).run_once(),
                    "retry",
                )
                self.assertEqual(queue.counts()["delivered"], 0)

    def test_expired_lease_after_fake_send_never_acks_message(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "isolated.sqlite")) as db:
                seed(db)
                queue = SQLiteOutboxDelivery(db, lease_seconds=10)
                clock_values = iter((NOW, NOW + timedelta(seconds=11)))
                result = AlertDeliveryWorker(
                    queue,
                    transport=FakeTransport(TransportResult("confirmed")),
                    clock=lambda: next(clock_values),
                ).run_once()
                self.assertEqual(result, "stale_lease")
                self.assertEqual(queue.counts()["delivered"], 0)
                self.assertEqual(len(SQLiteAlertJournal(db).pending()), 1)

    def test_exception_during_clock_or_database_access_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "isolated.sqlite")) as db:
                seed(db)
                queue = SQLiteOutboxDelivery(db)
                fake = FakeTransport(TransportResult("confirmed"))
                def invalid_clock() -> datetime:
                    raise RuntimeError("offline monitor clock unavailable")
                with self.assertRaises(RuntimeError):
                    AlertDeliveryWorker(
                        queue, transport=fake, clock=invalid_clock
                    ).run_once()
                self.assertEqual(queue.counts()["delivered"], 0)
                self.assertEqual(fake.calls, [])

    def test_two_workers_deliver_only_one_claim_on_shared_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "isolated.sqlite"
            with closing(connect(path)) as db:
                seed(db)
                SQLiteOutboxDelivery(db)
            lock = Lock()
            sends: list[str] = []
            gate = Barrier(2)

            class SharedFake:
                def submit(
                    self, *, idempotency_key: str, candidate: Mapping[str, object]
                ) -> TransportResult:
                    del candidate
                    with lock:
                        sends.append(idempotency_key)
                    return TransportResult("confirmed")

            fake = SharedFake()

            def run() -> str:
                with closing(connect(path)) as db:
                    queue = SQLiteOutboxDelivery(db)
                    gate.wait(timeout=10)
                    return AlertDeliveryWorker(
                        queue, transport=fake, clock=lambda: NOW
                    ).run_once()

            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(run) for _ in range(2)]
                outcomes = sorted(f.result(timeout=15) for f in futures)
            self.assertEqual(outcomes, ["delivered", "idle"])
            self.assertEqual(len(sends), 1)

    def test_invalid_transport_result_is_rejected_on_construction(self) -> None:
        for value in ("unknown", "", "confirmed SECRET", True, None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    TransportResult(value)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
