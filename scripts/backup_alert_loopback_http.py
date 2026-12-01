"""Explicitly opt-in loopback HTTP harness for the signed webhook receiver.

This is a DISPOSABLE ACCEPTANCE TEST SERVER: it never binds to a public
interface, does not support TLS, and is not a production-ready endpoint.
No CLI or automatic startup is provided. The caller owns the receiver,
its synthetic SQLite connection, and this HTTPServer's lifecycle.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
from socket import socket
from typing import Any

from backup_alert_webhook_receiver import ReceiverReply, SQLiteSignedWebhookReceiver

_ROUTE = "/api/v1/backup-alerts"
_BODY_LIMIT = 4096
_HEADER_LIMIT = 16
_HEADER_BYTES_LIMIT = 8192
_HEADER_FIELD_LIMIT = 1024
_CONFIRM = "isolated-loopback-http-test-only"


class _LoopbackServer(HTTPServer):
    """One request at a time, bound exclusively to IPv4 loopback."""

    def get_request(self) -> tuple[socket, Any]:
        connection, address = super().get_request()
        # A malicious/incomplete synthetic client cannot stall CI forever.
        connection.settimeout(2.0)
        return connection, address


def create_loopback_webhook_server(
    receiver: SQLiteSignedWebhookReceiver,
    *,
    confirmation: str,
) -> HTTPServer:
    """Create (but do NOT start) a loopback-only ephemeral-port server.

    The caller must explicitly confirm synthetic-only use and later call
    serve_forever() and shutdown(). No configurable bind address/port exists.
    """
    if (
        confirmation != _CONFIRM
        or not isinstance(receiver, SQLiteSignedWebhookReceiver)
    ):
        raise ValueError("Isolated synthetic webhook listener not authorized")

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "EvidenceOS-Synthetic"
        sys_version = ""

        def log_message(self, format: str, *args: object) -> None:
            # The inherited HTTP logger includes attacker-controlled paths
            # and may include request identifiers or private query strings.
            del format, args

        def log_error(self, format: str, *args: object) -> None:
            del format, args

        def send_error(
            self, code: int, message: str | None = None, explain: str | None = None
        ) -> None:
            # Do not generate default HTML pages or log raw request details.
            del message, explain
            self._reply(code)

        def _reply(self, status: int, body: bytes = b"", headers: dict[str, str] | None = None) -> None:
            if any(key != "X-EvidenceOS-Receipt" for key in (headers or {})):
                # Validate before writing response bytes.
                status, body, headers = 503, b"", None
            self.send_response_only(status)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            self.send_header("Content-Length", str(len(body)))
            if body:
                self.send_header("Content-Type", "application/json")
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.close_connection = True
            if body:
                self.wfile.write(body)

        def handle_expect_100(self) -> bool:
            self._reply(417)
            return False

        def _one_header(self, name: str) -> str | None:
            values = self.headers.get_all(name, [])
            if len(values) != 1:
                return None
            return values[0]

        def do_POST(self) -> None:
            # Do not accept ambiguous HTTP framing, proxy-style routing,
            # control bytes or excessively large parsed header fields.
            # These limits are defense-in-depth after stdlib parsing;
            # this remains a non-production localhost-only harness.
            if self.request_version != "HTTP/1.1":
                self._reply(505)
                return
            header_bytes = 0
            for name, value in self.headers.items():
                if (
                    len(name) > 64
                    or len(value) > _HEADER_FIELD_LIMIT
                    or any(ord(char) < 33 or ord(char) > 126 for char in name)
                    or any(ord(char) < 32 or ord(char) > 126 for char in value)
                ):
                    self._reply(431)
                    return
                header_bytes += len(name) + len(value) + 4
            if header_bytes > _HEADER_BYTES_LIMIT:
                self._reply(431)
                return
            if (
                self.headers.get_all("Upgrade")
                or self.headers.get_all("Forwarded")
                or self.headers.get_all("X-Forwarded-Host")
                or self.headers.get_all("X-Original-URL")
                or self.headers.get_all("X-Rewrite-URL")
            ):
                self._reply(400)
                return
            if self.path != _ROUTE:
                self._reply(404)
                return
            if len(self.headers) > _HEADER_LIMIT:
                self._reply(431)
                return
            expected_host = f"127.0.0.1:{self.server.server_port}"
            if self._one_header("Host") != expected_host:
                self._reply(400)
                return
            if self._one_header("Content-Type") != "application/json":
                self._reply(415)
                return
            if (
                self.headers.get_all("Transfer-Encoding")
                or self.headers.get_all("Expect")
            ):
                self._reply(400)
                return
            length = self._one_header("Content-Length")
            if length is None:
                self._reply(411 if not self.headers.get_all("Content-Length") else 400)
                return
            if (
                not length.isascii()
                or not length.isdecimal()
                or length.startswith("0")
                or len(length) > 4
            ):
                self._reply(400)
                return
            size = int(length)
            if size > _BODY_LIMIT:
                self._reply(413)
                return
            if size == 0:
                self._reply(400)
                return
            signature = self._one_header("X-EvidenceOS-Signature")
            key = self._one_header("X-EvidenceOS-Idempotency-Key")
            if signature is None or key is None:
                self._reply(400)
                return
            try:
                body = self.rfile.read(size)
                if len(body) != size:
                    self._reply(400)
                    return
                reply: ReceiverReply = receiver.receive(
                    body=body, signature=signature, idempotency_key=key
                )
            except (OSError, ValueError, RuntimeError):
                # No secrets, HTTP body or backtrace in the response.
                self._reply(503)
                return
            self._reply(reply.status, reply.body, reply.headers)

        def do_GET(self) -> None:
            self._reply(405)

        def do_PUT(self) -> None:
            self._reply(405)

        def do_DELETE(self) -> None:
            self._reply(405)

        def do_HEAD(self) -> None:
            self._reply(405)

        def do_OPTIONS(self) -> None:
            self._reply(405)

        def do_PATCH(self) -> None:
            self._reply(405)

        def do_TRACE(self) -> None:
            self._reply(405)

        def do_CONNECT(self) -> None:
            self._reply(405)

    # The bind hostname is fixed. Passing a non-loopback address is
    # impossible through this factory.
    server: HTTPServer = _LoopbackServer(("127.0.0.1", 0), Handler)
    if server.server_address[0] != "127.0.0.1":
        server.server_close()
        raise ValueError("Loopback HTTP listener binding failed")
    return server
