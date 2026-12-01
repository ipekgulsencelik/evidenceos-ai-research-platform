"""Adversarial local HTTP framing checks for the disposable webhook harness.

All tests bind solely to 127.0.0.1, use synthetic SQLite and send no
external traffic or real notification.
"""

from __future__ import annotations

import http.client
import socket
import unittest
from contextlib import closing

from test_backup_alert_loopback_http import _ROUTE, body, headers, listener, post


class LoopbackHTTPHardeningTests(unittest.TestCase):
    def test_http_1_0_is_refused(self) -> None:
        with listener() as (server, db, _receiver):
            with closing(
                http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            ) as conn:
                conn._http_vsn = 10
                conn._http_vsn_str = "HTTP/1.0"
                conn.request("POST", _ROUTE, body=body(), headers=headers(body()))
                response = conn.getresponse()
                self.assertEqual(response.status, 505)
                self.assertEqual(response.read(), b"")
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                0,
            )

    def test_oversized_field_and_overall_header_budget_are_refused(self) -> None:
        with listener() as (server, db, _receiver):
            port = server.server_port
            self.assertEqual(
                post(port, extra={"X-Padding": "A" * 1025})[0],
                431,
            )
            # 16 total headers, each within the per-field limit but
            # collectively over the 8 KiB application header budget.
            extra = {f"X-Pad-{index}": "B" * 900 for index in range(10)}
            self.assertEqual(post(port, extra=extra)[0], 431)
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                0,
            )

    def test_proxy_routing_and_upgrade_fields_are_refused(self) -> None:
        with listener() as (server, db, _receiver):
            for key, value in (
                ("Forwarded", "host=example.org"),
                ("X-Forwarded-Host", "example.org"),
                ("X-Original-URL", "/admin"),
                ("X-Rewrite-URL", "/admin"),
                ("Upgrade", "websocket"),
            ):
                with self.subTest(header=key):
                    self.assertEqual(
                        post(server.server_port, extra={key: value})[0],
                        400,
                    )
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                0,
            )

    def test_duplicate_host_and_length_are_refused(self) -> None:
        with listener() as (server, db, _receiver):
            for duplicate_name, duplicate_value in (
                ("Host", f"127.0.0.1:{server.server_port}"),
                ("Content-Length", str(len(body()))),
            ):
                with self.subTest(header=duplicate_name):
                    with closing(
                        http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                    ) as conn:
                        conn.putrequest("POST", _ROUTE)
                        conn.putheader("Content-Type", "application/json")
                        conn.putheader(
                            "X-EvidenceOS-Signature", headers(body())["X-EvidenceOS-Signature"]
                        )
                        conn.putheader("X-EvidenceOS-Idempotency-Key", headers(body())["X-EvidenceOS-Idempotency-Key"])
                        if duplicate_name == "Content-Length":
                            conn.putheader("Content-Length", str(len(body())))
                        conn.putheader(duplicate_name, duplicate_value)
                        conn.endheaders(body())
                        response = conn.getresponse()
                        self.assertEqual(response.status, 400)
                        response.read()
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                0,
            )

    def test_unsupported_methods_do_not_reach_the_receiver(self) -> None:
        with listener() as (server, db, _receiver):
            for method in ("OPTIONS", "HEAD", "PATCH", "TRACE", "CONNECT"):
                with self.subTest(method=method):
                    self.assertEqual(post(server.server_port, method=method)[0], 405)
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                0,
            )

    def test_incomplete_content_length_fails_without_persisting(self) -> None:
        with listener() as (server, db, _receiver):
            port = server.server_port
            signed = headers(body())
            # Declare full signed body but send only a prefix, then EOF.
            request = (
                f"POST {_ROUTE} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{port}\r\n"
                f"Content-Type: application/json\r\n"
                f"Content-Length: {len(body())}\r\n"
                f"X-EvidenceOS-Signature: {signed['X-EvidenceOS-Signature']}\r\n"
                f"X-EvidenceOS-Idempotency-Key: {signed['X-EvidenceOS-Idempotency-Key']}\r\n"
                "\r\n"
            ).encode("ascii") + body()[:25]
            with socket.create_connection(("127.0.0.1", port), timeout=3) as conn:
                conn.sendall(request)
                conn.shutdown(socket.SHUT_WR)
                response = conn.recv(4096)
                self.assertIn(b" 400 ", response)
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                0,
            )

    def test_single_request_per_connection_prevents_pipelined_replay(self) -> None:
        with listener() as (server, db, _receiver):
            port = server.server_port
            signed = headers(body())
            wire = (
                f"POST {_ROUTE} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{port}\r\n"
                f"Content-Type: application/json\r\n"
                f"Content-Length: {len(body())}\r\n"
                f"X-EvidenceOS-Signature: {signed['X-EvidenceOS-Signature']}\r\n"
                f"X-EvidenceOS-Idempotency-Key: {signed['X-EvidenceOS-Idempotency-Key']}\r\n"
                "\r\n"
            ).encode("ascii") + body()
            with socket.create_connection(("127.0.0.1", port), timeout=3) as conn:
                conn.sendall(wire + wire)
                conn.shutdown(socket.SHUT_WR)
                response = bytearray()
                while True:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    response.extend(chunk)
                self.assertEqual(response.count(b"HTTP/1.1 202"), 1)
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM backup_alert_webhook_inbox").fetchone()[0],
                1,
            )


if __name__ == "__main__":
    unittest.main()
