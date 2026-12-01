"""Opt-in HTTPS, signed webhook transport for bounded backup alarm candidates.

Disabled by default. No endpoint, DNS service, credential, scheduler or
production integration is configured by this repository. Tests inject a
fake sender and never use external network access.

This adapter can only attest to a receiver that explicitly acknowledges a
signed receipt; it cannot prove human receipt or backup recoverability.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import re
import ssl
from collections.abc import Callable, Mapping
from contextlib import closing
from typing import Any, Protocol
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)

from backup_alert_delivery_worker import TransportResult
from backup_alert_sqlite_journal import _EVENT_ID, _decode_outbox

_HOST = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_MAX_RESPONSE_BYTES = 1024
_MAX_REQUEST_BYTES = 4096
_RECEIPT_KEYS = frozenset({"status", "idempotency_key"})


class WebhookResponse(Protocol):
    status: int

    def read(self, size: int = -1) -> bytes: ...

    def getheader(self, name: str) -> str | None: ...

    def close(self) -> None: ...


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Request, fp: object, code: int, msg: str,
        headers: object, newurl: str
    ) -> None:
        del req, fp, code, msg, headers, newurl
        return None


def _real_https_send(request: Request, timeout_seconds: int) -> WebhookResponse:
    # No implicit OS/env HTTP proxies, and absolutely no redirects to
    # different destinations. TLS chain and host verification are enabled.
    opener = build_opener(
        ProxyHandler({}),
        HTTPSHandler(context=ssl.create_default_context()),
        _NoRedirect(),
    )
    return opener.open(request, timeout=timeout_seconds)


def _safe_endpoint(endpoint: str, exact_hostname: str) -> None:
    """Constrain the configured destination, not caller-supplied URLs."""
    if (
        not isinstance(endpoint, str)
        or not isinstance(exact_hostname, str)
        or exact_hostname != exact_hostname.lower()
        or _HOST.fullmatch(exact_hostname) is None
    ):
        raise ValueError("Invalid reviewed webhook destination")
    try:
        parsed = urlsplit(endpoint)
        hostname = parsed.hostname
        port = parsed.port
        ipaddress.ip_address(exact_hostname)
        raise ValueError("IP-address webhooks are prohibited")
    except ValueError as exc:
        # ipaddress raises for a DNS name; URL parsing errors are still
        # rejected by the checks below.
        if "Invalid" in str(exc) or "Port" in str(exc):
            raise ValueError("Invalid reviewed webhook destination") from None
    try:
        parsed = urlsplit(endpoint)
        hostname, port = parsed.hostname, parsed.port
    except ValueError:
        raise ValueError("Invalid reviewed webhook destination") from None

    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or hostname != exact_hostname
        or port not in (None, 443)
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or not (parsed.path == "" or parsed.path.startswith("/"))
        or ".." in parsed.path
        or "%" in parsed.path
        or exact_hostname == "localhost"
        or exact_hostname.endswith((".local", ".internal", ".localhost"))
    ):
        raise ValueError("Invalid reviewed webhook destination")


def _json_no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    item: dict[str, Any] = {}
    for key, value in pairs:
        if key in item:
            raise ValueError("Duplicate receipt field")
        item[key] = value
    return item


def _digest(key: bytes, context: bytes, body: bytes) -> str:
    return "sha256=" + hmac.new(key, context + body, hashlib.sha256).hexdigest()


def _status_result(status: int) -> TransportResult:
    if status == 429:
        return TransportResult("rate_limited")
    if status in (408, 425) or status >= 500:
        return TransportResult("provider_unavailable")
    if status in (400, 401, 403, 404, 405, 410, 413, 415, 422):
        return TransportResult("permanent")
    # 2xx alone does not prove delivery; 3xx is never followed.
    return TransportResult("provider_unavailable")


class HttpsSignedWebhookTransport:
    """Opt-in HTTP sender; default is disabled, so no requests are made.

    Only a reviewed exact public hostname may be configured. An operator
    must also enforce network-level egress restrictions: DNS rebinding is
    NOT prevented by pure URL validation.
    """

    def __init__(
        self,
        *,
        enabled: bool = False,
        endpoint: str | None = None,
        exact_hostname: str | None = None,
        secret: bytes | None = None,
        timeout_seconds: int = 5,
        sender: Callable[[Request, int], WebhookResponse] | None = None,
    ) -> None:
        if type(enabled) is not bool or type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 10:
            raise ValueError("Invalid webhook activation or timeout")
        if enabled:
            if endpoint is None or exact_hostname is None:
                raise ValueError("Webhook requires an exact reviewed destination")
            _safe_endpoint(endpoint, exact_hostname)
            if not isinstance(secret, bytes) or len(secret) < 32:
                raise ValueError("Webhook requires a protected strong signing key")
        self._enabled = enabled
        self._endpoint = endpoint
        self._secret = secret
        self._timeout_seconds = timeout_seconds
        self._sender = sender if sender is not None else _real_https_send

    def submit(
        self, *, idempotency_key: str, candidate: Mapping[str, object]
    ) -> TransportResult:
        if not self._enabled:
            return TransportResult("provider_unavailable")
        if (
            not isinstance(idempotency_key, str)
            or _EVENT_ID.fullmatch(idempotency_key) is None
            or not isinstance(candidate, Mapping)
        ):
            return TransportResult("permanent")
        assert self._secret is not None and self._endpoint is not None
        try:
            # Enforce the journal's field and value allowlist before any I/O.
            safe_candidate = _decode_outbox(
                json.dumps(dict(candidate), separators=(",", ":"), sort_keys=True)
            )
            body = json.dumps(
                {
                    "schema_version": 1,
                    "idempotency_key": idempotency_key,
                    "candidate": safe_candidate,
                },
                separators=(",", ":"),
                sort_keys=True,
                ensure_ascii=True,
            ).encode("ascii")
            if len(body) > _MAX_REQUEST_BYTES:
                return TransportResult("permanent")
            signature = _digest(self._secret, b"evidenceos.webhook.request.v1\n", body)
            req = Request(
                self._endpoint,
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "X-EvidenceOS-Signature": signature,
                    "X-EvidenceOS-Idempotency-Key": idempotency_key,
                },
            )
            try:
                response = self._sender(req, self._timeout_seconds)
            except HTTPError as exc:
                try:
                    return _status_result(exc.code)
                finally:
                    exc.close()
            with closing(response):
                if response.status != 200:
                    return _status_result(response.status)
                raw = response.read(_MAX_RESPONSE_BYTES + 1)
                if not isinstance(raw, bytes) or len(raw) > _MAX_RESPONSE_BYTES:
                    return TransportResult("provider_unavailable")
                expected = _digest(self._secret, b"evidenceos.webhook.receipt.v1\n", raw)
                receipt = response.getheader("X-EvidenceOS-Receipt")
                if not isinstance(receipt, str) or not hmac.compare_digest(expected, receipt):
                    return TransportResult("provider_unavailable")
                parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=_json_no_duplicates)
                if (
                    not isinstance(parsed, dict)
                    or set(parsed) != _RECEIPT_KEYS
                    or parsed["status"] != "delivered"
                    or parsed["idempotency_key"] != idempotency_key
                ):
                    return TransportResult("provider_unavailable")
                return TransportResult("confirmed")
        except Exception:
            # Do not echo URL, key, provider response body, query or tokens.
            return TransportResult("provider_unavailable")
