"""Synthetic HTTPS webhook contract tests: never open a real socket."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from backup_alert_delivery import SQLiteOutboxDelivery
from backup_alert_delivery_worker import AlertDeliveryWorker
from backup_alert_https_webhook import (
    HttpsSignedWebhookTransport,
    _NoRedirect,
    _real_https_send,
)
from backup_alert_sqlite_journal import SQLiteAlertJournal
from test_backup_alert_lifecycle import blocked_policy
from test_backup_recovery_evidence import NOW, evidence

HOST = "alerts.example.org"
ENDPOINT = "https://alerts.example.org/api/v1/backup-alerts"
KEY = b"synthetic-only-hmac-secret-32-bytes-no-production-key"
EVENT_ID = "a" * 32
CANDIDATE = {
    "event": "evidenceos.backup.alert.notification_candidate",
    "action": "raise",
    "release_decision": "block_release",
    "assurance": "self_reported_untrusted",
    "severity": "critical",
    "families": ["wal_archiving"],
    "reason_codes": ["wal.archive_gap_exceeded"],
}


class FakeResponse:
    def __init__(
        self, *, status: int = 200, raw: bytes = b"", signature: str | None = None
    ) -> None:
        self.status = status
        self.raw = raw
        self.signature = signature
        self.closed = False

    def read(self, size: int = -1) -> bytes:
        return self.raw[:size]

    def getheader(self, name: str) -> str | None:
        return self.signature if name.lower() == "x-evidenceos-receipt" else None

    def close(self) -> None:
        self.closed = True


def receipt(
    event_id: str = EVENT_ID,
    *, status: str = "delivered",
) -> FakeResponse:
    raw = json.dumps(
        {"status": status, "idempotency_key": event_id},
        separators=(",", ":"),
    ).encode("utf-8")
    signature = "sha256=" + hmac.new(
        KEY, b"evidenceos.webhook.receipt.v1\n" + raw, hashlib.sha256
    ).hexdigest()
    return FakeResponse(raw=raw, signature=signature)


def enabled(sender: object) -> HttpsSignedWebhookTransport:
    return HttpsSignedWebhookTransport(
        enabled=True,
        endpoint=ENDPOINT,
        exact_hostname=HOST,
        secret=KEY,
        sender=sender,  # type: ignore[arg-type]
    )


class SignedWebhookTests(unittest.TestCase):
    def test_disabled_by_default_never_calls_sender(self) -> None:
        calls: list[str] = []

        def forbidden(*_args: object) -> FakeResponse:
            calls.append("network")
            raise AssertionError("Disabled transport attempted HTTP")

        adapter = HttpsSignedWebhookTransport(sender=forbidden)
        self.assertEqual(
            adapter.submit(idempotency_key=EVENT_ID, candidate=CANDIDATE).outcome,
            "provider_unavailable",
        )
        self.assertEqual(calls, [])

    def test_exact_https_host_and_secret_are_required(self) -> None:
        forbidden = (
            "http://alerts.example.org/api",
            "https://127.0.0.1/api",
            "https://localhost/api",
            "https://alerts.example.org:8443/api",
            "https://user:pass@alerts.example.org/api",
            "https://alerts.example.org/api?secret=1",
            "https://alerts.example.org/api#fragment",
            "https://alerts.example.org/../admin",
            "https://another.example.org/api",
        )
        for address in forbidden:
            with self.subTest(address=address):
                with self.assertRaises(ValueError):
                    HttpsSignedWebhookTransport(
                        enabled=True,
                        endpoint=address,
                        exact_hostname=HOST,
                        secret=KEY,
                    )
        with self.assertRaises(ValueError):
            HttpsSignedWebhookTransport(
                enabled=True,
                endpoint=ENDPOINT,
                exact_hostname=HOST,
                secret=b"short",
            )
        with self.assertRaises(ValueError):
            HttpsSignedWebhookTransport(
                enabled=True,
                endpoint=ENDPOINT,
                exact_hostname=HOST,
                secret=KEY,
                timeout_seconds=100,
            )

    def test_valid_signed_receipt_and_signed_request(self) -> None:
        response = receipt()
        captured: list[object] = []

        def sender(req: object, timeout: int) -> FakeResponse:
            captured.append((req, timeout))
            return response

        self.assertEqual(
            enabled(sender).submit(
                idempotency_key=EVENT_ID, candidate=CANDIDATE
            ).outcome,
            "confirmed",
        )
        self.assertTrue(response.closed)
        self.assertEqual(len(captured), 1)
        req, timeout = captured[0]
        self.assertEqual(timeout, 5)
        self.assertEqual(req.full_url, ENDPOINT)
        self.assertEqual(req.get_method(), "POST")
        headers = {k.lower(): v for k, v in req.header_items()}
        self.assertEqual(headers["x-evidenceos-idempotency-key"], EVENT_ID)
        signature = "sha256=" + hmac.new(
            KEY, b"evidenceos.webhook.request.v1\n" + req.data, hashlib.sha256
        ).hexdigest()
        self.assertEqual(headers["x-evidenceos-signature"], signature)
        body = json.loads(req.data.decode("ascii"))
        self.assertEqual(
            set(body), {"schema_version", "candidate", "idempotency_key"}
        )
        self.assertEqual(body["candidate"], CANDIDATE)
        self.assertNotIn(KEY.decode("ascii"), req.data.decode("ascii"))

    def test_wrong_receipts_never_acknowledge(self) -> None:
        cases = [
            FakeResponse(status=202),
            FakeResponse(raw=receipt().raw),
            FakeResponse(raw=receipt("b" * 32).raw,
                         signature=receipt("b" * 32).signature),
            receipt(status="accepted"),
            FakeResponse(raw=b"{" + b"a" * 2048 + b"}", signature="sha256=x"),
            FakeResponse(raw=b'{"status":"delivered","status":"delivered"}',
                         signature="sha256=bogus"),
        ]
        for response in cases:
            with self.subTest(status=response.status, body_length=len(response.raw)):
                result = enabled(lambda req, timeout: response).submit(
                    idempotency_key=EVENT_ID, candidate=CANDIDATE
                )
                self.assertEqual(result.outcome, "provider_unavailable")
                self.assertTrue(response.closed)

    def test_http_failure_mapping_and_redirect_refusal(self) -> None:
        for status, expected in (
            (302, "provider_unavailable"),
            (408, "provider_unavailable"),
            (429, "rate_limited"),
            (503, "provider_unavailable"),
            (401, "permanent"),
            (404, "permanent"),
        ):
            with self.subTest(status=status):
                def sender(_request: object, _timeout: int) -> FakeResponse:
                    raise HTTPError(ENDPOINT, status, "DO-NOT-LOG-SECRET", {}, io.BytesIO())

                result = enabled(sender).submit(
                    idempotency_key=EVENT_ID, candidate=CANDIDATE
                )
                self.assertEqual(result.outcome, expected)
        self.assertIsNone(
            _NoRedirect().redirect_request(
                None, None, 302, "redirect", None, "http://127.0.0.1/admin"
            )
        )

    def test_wrong_candidate_or_event_id_never_sends(self) -> None:
        called: list[bool] = []

        def forbidden(*_args: object) -> FakeResponse:
            called.append(True)
            return receipt()

        bad_candidate = dict(CANDIDATE, secret_token="NEVER-SEND-THIS")
        for event_id, candidate in (
            ("not-hex", CANDIDATE),
            (EVENT_ID, bad_candidate),
        ):
            with self.subTest(event_id=event_id):
                result = enabled(forbidden).submit(
                    idempotency_key=event_id, candidate=candidate
                )
                self.assertNotEqual(result.outcome, "confirmed")
        self.assertEqual(called, [])

    def test_tls_sender_has_no_redirect_or_environment_proxy(self) -> None:
        constructed: list[object] = []

        class NoNetworkOpener:
            def open(self, req: object, timeout: int) -> FakeResponse:
                del req, timeout
                return FakeResponse(status=503)

        def make_opener(*handlers: object) -> NoNetworkOpener:
            constructed.extend(handlers)
            return NoNetworkOpener()

        with patch("backup_alert_https_webhook.build_opener", side_effect=make_opener):
            _real_https_send(None, 5).close()  # type: ignore[arg-type]
        self.assertTrue(any(isinstance(x, _NoRedirect) for x in constructed))
        proxy_handlers = [x for x in constructed if x.__class__.__name__ == "ProxyHandler"]
        self.assertEqual(len(proxy_handlers), 1)
        self.assertEqual(proxy_handlers[0].proxies, {})

    def test_fake_receiver_can_drive_worker_without_external_network(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db = sqlite3.connect(
                str(Path(directory) / "synthetic.sqlite"),
                isolation_level=None,
            )
            try:
                db.execute("PRAGMA journal_mode=WAL")
                event_id = SQLiteAlertJournal(db).evaluate(
                    blocked_policy(), evidence(), now=NOW
                )["outbox_id"]
                queue = SQLiteOutboxDelivery(db)
                fake_transport = enabled(
                    lambda req, timeout: receipt(event_id)
                )
                worker = AlertDeliveryWorker(
                    queue, transport=fake_transport, clock=lambda: NOW
                )
                self.assertEqual(worker.run_once(), "delivered")
                self.assertEqual(worker.run_once(), "idle")
                self.assertEqual(queue.counts()["delivered"], 1)
                self.assertEqual(SQLiteAlertJournal(db).pending(), [])
            finally:
                db.close()

    def test_invalid_receipt_in_worker_remains_retryable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db = sqlite3.connect(
                str(Path(directory) / "synthetic.sqlite"),
                isolation_level=None,
            )
            try:
                db.execute("PRAGMA journal_mode=WAL")
                SQLiteAlertJournal(db).evaluate(
                    blocked_policy(), evidence(), now=NOW
                )
                worker = AlertDeliveryWorker(
                    SQLiteOutboxDelivery(db),
                    transport=enabled(
                        lambda req, timeout: FakeResponse(status=200, raw=b"{}")
                    ),
                    clock=lambda: NOW,
                )
                self.assertEqual(worker.run_once(), "retry")
                self.assertEqual(
                    db.execute(
                        "SELECT last_failure_code FROM backup_alert_delivery"
                    ).fetchone()[0],
                    "provider_unavailable",
                )
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
