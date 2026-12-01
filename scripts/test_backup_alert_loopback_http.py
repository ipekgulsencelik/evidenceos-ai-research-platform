"""Real loopback HTTP acceptance tests; synthetic SQLite, zero public I/O."""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Thread
from typing import Iterator
from urllib.request import Request

from backup_alert_https_webhook import HttpsSignedWebhookTransport
from backup_alert_loopback_http import create_loopback_webhook_server
from backup_alert_webhook_receiver import SQLiteSignedWebhookReceiver
from test_backup_alert_https_webhook import CANDIDATE, ENDPOINT, EVENT_ID, HOST, KEY
from test_backup_alert_webhook_receiver import SyntheticVerifier, AUTHORIZED_PROOF

_ROUTE = "/api/v1/backup-alerts"


def body(event_id: str = EVENT_ID, *, candidate: dict[str, object] | None = None) -> bytes:
    return json.dumps(
        {
            "schema_version": 1,
            "idempotency_key": event_id,
            "candidate": CANDIDATE if candidate is None else candidate,
        },
        separators=(",", ":"),
        sort_keys=True,
        ensure_ascii=True,
    ).encode("ascii")


def headers(content: bytes, *, key: str = EVENT_ID) -> dict[str, str]:
    digest = "sha256=" + hmac.new(
        KEY, b"evidenceos.webhook.request.v1\n" + content, hashlib.sha256
    ).hexdigest()
    return {
        "Content-Type": "application/json",
        "X-EvidenceOS-Signature": digest,
        "X-EvidenceOS-Idempotency-Key": key,
    }


@contextmanager
def listener(*, proof_verifier: object = None) -> Iterator[tuple[object, sqlite3.Connection, SQLiteSignedWebhookReceiver]]:
    with tempfile.TemporaryDirectory(prefix="evidenceos-loopback-") as directory:
        db = sqlite3.connect(
            str(Path(directory) / "synthetic-inbox.sqlite"),
            isolation_level=None,
            check_same_thread=False,
        )
        db.execute("PRAGMA journal_mode=WAL")
        receiver = SQLiteSignedWebhookReceiver(
            db, enabled=True, secret=KEY, verifier=proof_verifier
        )
        server = create_loopback_webhook_server(
            receiver, confirmation="isolated-loopback-http-test-only"
        )
        runner = Thread(target=server.serve_forever, daemon=True)
        runner.start()
        try:
            yield server, db, receiver
        finally:
            server.shutdown()
            server.server_close()
            runner.join(timeout=3)
            db.close()


def post(
    port: int,
    *,
    data: bytes | None = None,
    method: str = "POST",
    path: str = _ROUTE,
    extra: dict[str, str] | None = None,
) -> tuple[int, bytes, dict[str, str]]:
    payload = body() if data is None else data
    header = headers(payload)
    if extra:
        header.update(extra)
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as connection:
        connection.request(method, path, body=payload, headers=header)
        response = connection.getresponse()
        result = (
            response.status,
            response.read(),
            {name.lower(): value for name, value in response.getheaders()},
        )
    return result


class LoopbackWebhookHTTPTests(unittest.TestCase):
    def test_listener_needs_explicit_opt_in_and_binds_only_ipv4_loopback(self) -> None:
        with self.assertRaises(ValueError):
            create_loopback_webhook_server(
                SQLiteSignedWebhookReceiver(), confirmation="production"
            )
        with listener() as (server, _db, _receiver):
            self.assertEqual(server.server_address[0], "127.0.0.1")
            self.assertGreater(server.server_port, 0)
            self.assertNotEqual(server.server_port, 443)

    def test_real_http_signed_request_is_pending_and_idempotent(self) -> None:
        with listener() as (server, db, _receiver):
            first = post(server.server_port)
            again = post(server.server_port)
            self.assertEqual(first[0], 202)
            self.assertEqual(again[0], 202)
            self.assertEqual(first[1], b"")
            self.assertEqual(first[2]["cache-control"], "no-store")
            self.assertEqual(first[2]["x-content-type-options"], "nosniff")
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                1,
            )
            self.assertEqual(
                db.execute(
                    "SELECT status FROM backup_alert_webhook_inbox"
                ).fetchone()[0],
                "pending",
            )

    def test_bad_signature_tampering_and_duplicate_headers_rejected(self) -> None:
        with listener() as (server, db, _receiver):
            port = server.server_port
            invalid = post(port, extra={"X-EvidenceOS-Signature": "sha256=0"})
            self.assertEqual(invalid[0], 400)
            self.assertEqual(post(port, data=body() + b" ")[0], 202)
            self.assertEqual(post(port, data=body())[0], 409)
            with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as conn:
                conn.putrequest("POST", _ROUTE)
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", str(len(body())))
                conn.putheader("X-EvidenceOS-Signature", headers(body())["X-EvidenceOS-Signature"])
                conn.putheader("X-EvidenceOS-Signature", headers(body())["X-EvidenceOS-Signature"])
                conn.putheader("X-EvidenceOS-Idempotency-Key", EVENT_ID)
                conn.endheaders(body())
                resp = conn.getresponse()
                self.assertEqual(resp.status, 400)
                resp.read()
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                1,
            )

    def test_request_limits_path_content_type_and_host_are_enforced(self) -> None:
        with listener() as (server, db, _receiver):
            port = server.server_port
            self.assertEqual(post(port, method="GET")[0], 405)
            self.assertEqual(post(port, path="/api/v1/other")[0], 404)
            self.assertEqual(post(port, path=_ROUTE + "?token=hidden")[0], 404)
            self.assertEqual(
                post(port, extra={"Content-Type": "text/plain"})[0], 415
            )
            self.assertEqual(
                post(port, extra={"Host": "untrusted.example.org"})[0], 400
            )
            self.assertEqual(post(port, data=b"X" * 4097)[0], 413)
            self.assertEqual(post(port, extra={"Transfer-Encoding": "chunked"})[0], 400)
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                0,
            )

    def test_no_200_receipt_until_synthetic_proof_is_verified(self) -> None:
        with listener(proof_verifier=SyntheticVerifier()) as (server, db, receiver):
            port = server.server_port
            self.assertEqual(post(port)[0], 202)
            digest = hashlib.sha256(body()).hexdigest()
            self.assertFalse(
                receiver.confirm_delivered(
                    idempotency_key=EVENT_ID,
                    payload_digest=digest,
                    proof=b"invalid",
                )
            )
            self.assertEqual(post(port)[0], 202)
            self.assertTrue(
                receiver.confirm_delivered(
                    idempotency_key=EVENT_ID,
                    payload_digest=digest,
                    proof=AUTHORIZED_PROOF,
                )
            )
            confirmed = post(port)
            self.assertEqual(confirmed[0], 200)
            self.assertEqual(
                json.loads(confirmed[1]), {"idempotency_key": EVENT_ID, "status": "delivered"}
            )
            expected = "sha256=" + hmac.new(
                KEY, b"evidenceos.webhook.receipt.v1\n" + confirmed[1], hashlib.sha256
            ).hexdigest()
            self.assertEqual(confirmed[2]["x-evidenceos-receipt"], expected)
            self.assertEqual(post(port), confirmed)

    def test_existing_sender_verifies_receipt_over_real_loopback_http(self) -> None:
        # Bridge the sender's strict synthetic external HTTPS URL to an
        # explicitly confirmed local test receiver. No HTTPS is disabled
        # in the sender, and NO remote HTTPS connection is attempted.
        with listener(proof_verifier=SyntheticVerifier()) as (server, _db, receiver):
            port = server.server_port

            class FakeNetworkResponse:
                def __init__(self, status: int, content: bytes, response_headers: dict[str, str]):
                    self.status = status
                    self._content = content
                    self._headers = response_headers
                def read(self, size: int = -1) -> bytes:
                    return self._content[:size]
                def getheader(self, name: str) -> str | None:
                    return self._headers.get(name.lower())
                def close(self) -> None:
                    return None

            def bridge(request: Request, timeout_seconds: int) -> FakeNetworkResponse:
                self.assertEqual(request.full_url, ENDPOINT)
                self.assertEqual(request.get_method(), "POST")
                request_headers = {key: value for key, value in request.header_items()}
                # Real HTTP is limited to local loopback.
                with closing(
                    http.client.HTTPConnection("127.0.0.1", port, timeout=timeout_seconds)
                ) as connection:
                    connection.request(
                        "POST", _ROUTE, body=request.data, headers=request_headers
                    )
                    response = connection.getresponse()
                    return FakeNetworkResponse(
                        response.status,
                        response.read(),
                        {k.lower(): v for k, v in response.getheaders()},
                    )

            sender = HttpsSignedWebhookTransport(
                enabled=True,
                endpoint=ENDPOINT,
                exact_hostname=HOST,
                secret=KEY,
                sender=bridge,
            )
            self.assertEqual(
                sender.submit(idempotency_key=EVENT_ID, candidate=CANDIDATE).outcome,
                "provider_unavailable",
            )
            self.assertTrue(
                receiver.confirm_delivered(
                    idempotency_key=EVENT_ID,
                    payload_digest=hashlib.sha256(body()).hexdigest(),
                    proof=AUTHORIZED_PROOF,
                )
            )
            self.assertEqual(
                sender.submit(idempotency_key=EVENT_ID, candidate=CANDIDATE).outcome,
                "confirmed",
            )


if __name__ == "__main__":
    unittest.main()
