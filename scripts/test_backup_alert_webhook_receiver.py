"""No-network contract tests for the offline signed webhook inbox."""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from threading import Barrier
from urllib.error import HTTPError
from urllib.request import Request

from backup_alert_delivery import SQLiteOutboxDelivery
from backup_alert_delivery_worker import AlertDeliveryWorker
from backup_alert_https_webhook import HttpsSignedWebhookTransport
from backup_alert_sqlite_journal import SQLiteAlertJournal
from backup_alert_webhook_receiver import SQLiteSignedWebhookReceiver
from test_backup_alert_https_webhook import CANDIDATE, ENDPOINT, EVENT_ID, HOST, KEY
from test_backup_alert_lifecycle import blocked_policy
from test_backup_recovery_evidence import NOW, evidence

AUTHORIZED_PROOF = b"synthetic-downstream-delivery-proof"


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(str(path), timeout=5, isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    return db


def request_payload(
    event_id: str = EVENT_ID,
    *,
    candidate: dict[str, object] | None = None,
) -> bytes:
    return json.dumps(
        {
            "schema_version": 1,
            "idempotency_key": event_id,
            "candidate": CANDIDATE if candidate is None else candidate,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def signed_call(
    receiver: SQLiteSignedWebhookReceiver,
    body: bytes,
    *,
    event_id: str = EVENT_ID,
    secret: bytes = KEY,
):
    signature = "sha256=" + hmac.new(
        secret, b"evidenceos.webhook.request.v1\n" + body, hashlib.sha256
    ).hexdigest()
    return receiver.receive(
        body=body, signature=signature, idempotency_key=event_id
    )


class SyntheticVerifier:
    def verified(
        self, *, idempotency_key: str, payload_digest: str, proof: bytes
    ) -> bool:
        return (
            len(idempotency_key) == 32
            and len(payload_digest) == 64
            and hmac.compare_digest(proof, AUTHORIZED_PROOF)
        )


class ReceiverResponse:
    """Fake HTTPS response consumed by the existing sender adapter."""

    def __init__(self, status: int, body: bytes, headers: dict[str, str]):
        self.status = status
        self.body = body
        self.headers = headers

    def read(self, size: int = -1) -> bytes:
        return self.body[:size]

    def getheader(self, name: str) -> str | None:
        return self.headers.get(name)

    def close(self) -> None:
        return None


class SignedReceiverTests(unittest.TestCase):
    def test_disabled_by_default_does_not_create_db_or_acknowledge(self) -> None:
        receiver = SQLiteSignedWebhookReceiver()
        self.assertEqual(signed_call(receiver, request_payload()).status, 503)
        self.assertFalse(
            receiver.confirm_delivered(
                idempotency_key=EVENT_ID,
                payload_digest=hashlib.sha256(request_payload()).hexdigest(),
                proof=AUTHORIZED_PROOF,
            )
        )

    def test_signed_submission_is_pending_and_repeated_request_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "receiver.sqlite"
            with closing(connect(path)) as db:
                receiver = SQLiteSignedWebhookReceiver(
                    db, enabled=True, secret=KEY
                )
                first = signed_call(receiver, request_payload())
                second = signed_call(receiver, request_payload())
                self.assertEqual((first.status, second.status), (202, 202))
                self.assertEqual(first.headers, {})
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                    1,
                )
                state = db.execute(
                    "SELECT status,payload_digest FROM backup_alert_webhook_inbox"
                ).fetchone()
                self.assertEqual(state[0], "pending")
                self.assertEqual(state[1], hashlib.sha256(request_payload()).hexdigest())
            with closing(connect(path)) as db:
                again = SQLiteSignedWebhookReceiver(db, enabled=True, secret=KEY)
                self.assertEqual(signed_call(again, request_payload()).status, 202)

    def test_bad_signature_wrong_key_invalid_ids_and_oversized_body_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "receiver.sqlite")) as db:
                receiver = SQLiteSignedWebhookReceiver(
                    db, enabled=True, secret=KEY
                )
                body = request_payload()
                self.assertEqual(
                    signed_call(receiver, body, secret=b"not-the-right-signing-key").status,
                    401,
                )
                self.assertEqual(
                    receiver.receive(
                        body=body, signature="sha256=bad", idempotency_key=EVENT_ID
                    ).status,
                    400,
                )
                # A non-ASCII signature of the right length is a bad request,
                # not an unhandled TypeError from hmac.compare_digest.
                self.assertEqual(
                    receiver.receive(
                        body=body, signature="sha256=" + "\u00e9" * 64,
                        idempotency_key=EVENT_ID,
                    ).status,
                    400,
                )
                self.assertEqual(
                    signed_call(receiver, body, event_id="path/secret").status,
                    400,
                )
                self.assertEqual(
                    signed_call(receiver, b"x" * 4097).status,
                    400,
                )
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                    0,
                )

    def test_signed_malformed_json_or_secret_bearing_candidate_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "receiver.sqlite")) as db:
                receiver = SQLiteSignedWebhookReceiver(
                    db, enabled=True, secret=KEY
                )
                bad_candidate = dict(CANDIDATE, patient_text="SECRET_DATA")
                malformed = (
                    b'{"schema_version":1,"schema_version":1}',
                    b'{"schema_version":1,"idempotency_key":"bad"}',
                    request_payload(candidate=bad_candidate),
                    b"\xff",
                )
                for body in malformed:
                    with self.subTest(body_size=len(body)):
                        self.assertEqual(signed_call(receiver, body).status, 400)
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                    0,
                )

    def test_signed_reuse_of_event_id_with_changed_body_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "receiver.sqlite")) as db:
                receiver = SQLiteSignedWebhookReceiver(
                    db, enabled=True, secret=KEY
                )
                self.assertEqual(signed_call(receiver, request_payload()).status, 202)
                changed = dict(CANDIDATE, action="remind")
                self.assertEqual(
                    signed_call(receiver, request_payload(candidate=changed)).status,
                    409,
                )
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                    1,
                )

    def test_default_verifier_cannot_mark_delivery(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "receiver.sqlite")) as db:
                receiver = SQLiteSignedWebhookReceiver(
                    db, enabled=True, secret=KEY
                )
                raw = request_payload()
                signed_call(receiver, raw)
                self.assertFalse(
                    receiver.confirm_delivered(
                        idempotency_key=EVENT_ID,
                        payload_digest=hashlib.sha256(raw).hexdigest(),
                        proof=AUTHORIZED_PROOF,
                    )
                )
                self.assertEqual(signed_call(receiver, raw).status, 202)

    def test_proof_gate_then_stable_signed_receipts_and_sender_validation(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "receiver.sqlite")) as db:
                receiver = SQLiteSignedWebhookReceiver(
                    db, enabled=True, secret=KEY, verifier=SyntheticVerifier()
                )
                raw = request_payload()
                self.assertEqual(signed_call(receiver, raw).status, 202)
                digest = hashlib.sha256(raw).hexdigest()
                self.assertFalse(
                    receiver.confirm_delivered(
                        idempotency_key=EVENT_ID,
                        payload_digest=digest,
                        proof=b"wrong-proof",
                    )
                )
                self.assertFalse(
                    receiver.confirm_delivered(
                        idempotency_key=EVENT_ID,
                        payload_digest="0" * 64,
                        proof=AUTHORIZED_PROOF,
                    )
                )
                self.assertTrue(
                    receiver.confirm_delivered(
                        idempotency_key=EVENT_ID,
                        payload_digest=digest,
                        proof=AUTHORIZED_PROOF,
                    )
                )
                self.assertFalse(
                    receiver.confirm_delivered(
                        idempotency_key=EVENT_ID,
                        payload_digest=digest,
                        proof=AUTHORIZED_PROOF,
                    )
                )
                receipt = signed_call(receiver, raw)
                self.assertEqual(receipt.status, 200)
                self.assertEqual(signed_call(receiver, raw), receipt)

                def fake_sender(request: Request, _timeout: int) -> ReceiverResponse:
                    headers = {k.lower(): v for k, v in request.header_items()}
                    result = receiver.receive(
                        body=request.data,
                        signature=headers["x-evidenceos-signature"],
                        idempotency_key=headers["x-evidenceos-idempotency-key"],
                    )
                    return ReceiverResponse(result.status, result.body, result.headers)

                transport = HttpsSignedWebhookTransport(
                    enabled=True,
                    endpoint=ENDPOINT,
                    exact_hostname=HOST,
                    secret=KEY,
                    sender=fake_sender,
                )
                self.assertEqual(
                    transport.submit(
                        idempotency_key=EVENT_ID, candidate=CANDIDATE
                    ).outcome,
                    "confirmed",
                )

    def test_two_simultaneous_signed_requests_store_one_inbox_event(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "receiver.sqlite"
            with closing(connect(path)) as db:
                SQLiteSignedWebhookReceiver(db, enabled=True, secret=KEY)
            gate = Barrier(2)

            def submit() -> int:
                with closing(connect(path)) as db:
                    receiver = SQLiteSignedWebhookReceiver(
                        db, enabled=True, secret=KEY
                    )
                    gate.wait(timeout=10)
                    return signed_call(receiver, request_payload()).status

            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = [pool.submit(submit) for _ in range(2)]
                statuses = [job.result(timeout=15) for job in jobs]
            self.assertEqual(sorted(statuses), [202, 202])
            with closing(connect(path)) as db:
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                    1,
                )

    def test_worker_does_not_ack_until_receiver_has_verified_delivery(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "sender.sqlite")) as sender_db:
                with closing(connect(Path(folder) / "receiver.sqlite")) as receiver_db:
                    receiver = SQLiteSignedWebhookReceiver(
                        receiver_db,
                        enabled=True,
                        secret=KEY,
                        verifier=SyntheticVerifier(),
                    )
                    event_id = SQLiteAlertJournal(sender_db).evaluate(
                        blocked_policy(), evidence(), now=NOW
                    )["outbox_id"]
                    queue = SQLiteOutboxDelivery(sender_db)

                    def send(request: Request, _timeout: int) -> ReceiverResponse:
                        hdrs = {k.lower(): v for k, v in request.header_items()}
                        answer = receiver.receive(
                            body=request.data,
                            signature=hdrs["x-evidenceos-signature"],
                            idempotency_key=hdrs["x-evidenceos-idempotency-key"],
                        )
                        return ReceiverResponse(
                            answer.status, answer.body, answer.headers
                        )

                    transport = HttpsSignedWebhookTransport(
                        enabled=True,
                        endpoint=ENDPOINT,
                        exact_hostname=HOST,
                        secret=KEY,
                        sender=send,
                    )
                    first = AlertDeliveryWorker(
                        queue, transport=transport, clock=lambda: NOW
                    )
                    self.assertEqual(first.run_once(), "retry")
                    self.assertEqual(queue.counts()["delivered"], 0)
                    self.assertEqual(len(SQLiteAlertJournal(sender_db).pending()), 1)
                    payload_digest = receiver_db.execute(
                        """SELECT payload_digest FROM backup_alert_webhook_inbox
                           WHERE event_id=?""",
                        (event_id,),
                    ).fetchone()[0]
                    self.assertTrue(
                        receiver.confirm_delivered(
                            idempotency_key=event_id,
                            payload_digest=payload_digest,
                            proof=AUTHORIZED_PROOF,
                        )
                    )
                    later = NOW + timedelta(seconds=31)
                    second = AlertDeliveryWorker(
                        queue, transport=transport, clock=lambda: later
                    )
                    self.assertEqual(second.run_once(), "delivered")
                    self.assertEqual(queue.counts()["delivered"], 1)
                    self.assertEqual(SQLiteAlertJournal(sender_db).pending(), [])

    def test_verifier_exception_rolls_back_to_pending(self) -> None:
        class BrokenVerifier:
            def verified(
                self, *, idempotency_key: str, payload_digest: str, proof: bytes
            ) -> bool:
                raise RuntimeError("secret provider response must not be stored")

        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "receiver.sqlite")) as db:
                receiver = SQLiteSignedWebhookReceiver(
                    db, enabled=True, secret=KEY, verifier=BrokenVerifier()
                )
                raw = request_payload()
                signed_call(receiver, raw)
                with self.assertRaises(RuntimeError):
                    receiver.confirm_delivered(
                        idempotency_key=EVENT_ID,
                        payload_digest=hashlib.sha256(raw).hexdigest(),
                        proof=AUTHORIZED_PROOF,
                    )
                self.assertEqual(signed_call(receiver, raw).status, 202)

    def test_invalid_proof_and_receiver_configuration_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            with closing(connect(Path(folder) / "receiver.sqlite")) as db:
                with self.assertRaises(ValueError):
                    SQLiteSignedWebhookReceiver(db, enabled=True, secret=b"short")
                receiver = SQLiteSignedWebhookReceiver(db, enabled=True, secret=KEY)
                self.assertFalse(
                    receiver.confirm_delivered(
                        idempotency_key="../secret",
                        payload_digest="0" * 64,
                        proof=AUTHORIZED_PROOF,
                    )
                )
                self.assertFalse(
                    receiver.confirm_delivered(
                        idempotency_key=EVENT_ID,
                        payload_digest="0" * 64,
                        proof=b"x" * 4097,
                    )
                )


if __name__ == "__main__":
    unittest.main()
