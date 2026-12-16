"""Opt-in signed backup-alert webhook receiver: offline, SQLite-only reference.

No HTTP server, socket, external provider, notification delivery, or
production database is created by this module. Request authentication
and the exact receipt contract match backup_alert_https_webhook.py.

A successful authenticated submission is only PENDING. A "delivered"
receipt requires independently verified downstream proof; the built-in
verifier always denies that transition.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Protocol

from backup_alert_https_webhook import _digest, _json_no_duplicates
from backup_alert_sqlite_journal import _EVENT_ID, _decode_outbox

_REQUEST_KEYS = frozenset({"schema_version", "idempotency_key", "candidate"})
_MAX_BODY_BYTES = 4096
_MAX_PROOF_BYTES = 4096
_DIGEST = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class ReceiverReply:
    status: int
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)


class DeliveryProofVerifier(Protocol):
    """Must verify authenticated, independent downstream delivery evidence."""

    def verified(
        self, *, idempotency_key: str, payload_digest: str, proof: bytes
    ) -> bool: ...


class DenyAllProofVerifier:
    """Safe default. A signed request is NOT proof of notification delivery."""

    def verified(
        self, *, idempotency_key: str, payload_digest: str, proof: bytes
    ) -> bool:
        del idempotency_key, payload_digest, proof
        return False


class SQLiteSignedWebhookReceiver:
    """Inject a disposable SQLite connection, secret and optional verifier.

    No receiver endpoint is exposed here. Network/framework wiring and
    access control would require a separate design and security review.
    """

    def __init__(
        self,
        connection: sqlite3.Connection | None = None,
        *,
        enabled: bool = False,
        secret: bytes | None = None,
        verifier: DeliveryProofVerifier | None = None,
    ) -> None:
        if type(enabled) is not bool:
            raise ValueError("Invalid webhook receiver activation")
        if enabled:
            if (
                connection is None
                or connection.in_transaction
                or connection.isolation_level is not None
                or not isinstance(secret, bytes)
                or len(secret) < 32
            ):
                raise ValueError("Invalid isolated webhook receiver configuration")
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute(
                """CREATE TABLE IF NOT EXISTS backup_alert_webhook_inbox (
                     event_id TEXT PRIMARY KEY,
                     payload_digest TEXT NOT NULL,
                     status TEXT NOT NULL CHECK (status IN ('pending','delivered'))
                   )"""
            )
        self._enabled = enabled
        self._db = connection
        self._secret = secret
        self._verifier = verifier if verifier is not None else DenyAllProofVerifier()

    @staticmethod
    def _parse_request(raw: bytes, idempotency_key: str) -> None:
        try:
            message: Any = json.loads(
                raw.decode("utf-8"), object_pairs_hook=_json_no_duplicates
            )
            if (
                not isinstance(message, dict)
                or set(message) != _REQUEST_KEYS
                or type(message["schema_version"]) is not int
                or message["schema_version"] != 1
                or message["idempotency_key"] != idempotency_key
                or not isinstance(message["candidate"], dict)
            ):
                raise ValueError("Malformed webhook request")
            _decode_outbox(
                json.dumps(
                    message["candidate"],
                    sort_keys=True,
                    separators=(",", ":"),
                    ensure_ascii=True,
                )
            )
        except (UnicodeError, ValueError, TypeError):
            raise ValueError("Malformed webhook request") from None

    def receive(
        self,
        *,
        body: bytes,
        signature: str | None,
        idempotency_key: str | None,
    ) -> ReceiverReply:
        """Authenticate and deduplicate without claiming actual delivery."""
        if not self._enabled:
            return ReceiverReply(503)
        if (
            not isinstance(body, bytes)
            or len(body) == 0
            or len(body) > _MAX_BODY_BYTES
            or not isinstance(idempotency_key, str)
            or _EVENT_ID.fullmatch(idempotency_key) is None
            or not isinstance(signature, str)
            or not signature.isascii()
            or len(signature) != 71
            or not signature.startswith("sha256=")
        ):
            return ReceiverReply(400)
        assert self._secret is not None and self._db is not None
        expected = _digest(
            self._secret, b"evidenceos.webhook.request.v1\n", body
        )
        if not hmac.compare_digest(signature, expected):
            return ReceiverReply(401)
        try:
            self._parse_request(body, idempotency_key)
        except ValueError:
            return ReceiverReply(400)

        payload_digest = hashlib.sha256(body).hexdigest()
        self._db.execute("BEGIN IMMEDIATE")
        try:
            row = self._db.execute(
                "SELECT payload_digest,status FROM backup_alert_webhook_inbox WHERE event_id=?",
                (idempotency_key,),
            ).fetchone()
            if row is None:
                self._db.execute(
                    """INSERT INTO backup_alert_webhook_inbox(
                         event_id, payload_digest, status
                       ) VALUES (?,?,'pending')""",
                    (idempotency_key, payload_digest),
                )
                response = ReceiverReply(202)
            elif row[0] != payload_digest:
                response = ReceiverReply(409)
            elif row[1] == "pending":
                response = ReceiverReply(202)
            elif row[1] == "delivered":
                response = self._signed_receipt(idempotency_key)
            else:
                # Never auto-acknowledge unknown DB state.
                raise ValueError("Corrupted webhook inbox record")
            self._db.execute("COMMIT")
            return response
        except BaseException:
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")
            raise

    def _signed_receipt(self, event_id: str) -> ReceiverReply:
        assert self._secret is not None
        body = json.dumps(
            {"status": "delivered", "idempotency_key": event_id},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("ascii")
        signature = _digest(
            self._secret, b"evidenceos.webhook.receipt.v1\n", body
        )
        return ReceiverReply(
            200,
            body=body,
            headers={"X-EvidenceOS-Receipt": signature},
        )

    def confirm_delivered(
        self, *, idempotency_key: str, payload_digest: str, proof: bytes
    ) -> bool:
        """Only independently verified delivery evidence may mark delivered.

        The built-in verifier always denies. A future real verifier needs
        independently authenticated provider receipts and policy review.
        """
        if (
            not self._enabled
            or not isinstance(idempotency_key, str)
            or _EVENT_ID.fullmatch(idempotency_key) is None
            or not isinstance(payload_digest, str)
            or _DIGEST.fullmatch(payload_digest) is None
            or not isinstance(proof, bytes)
            or not 1 <= len(proof) <= _MAX_PROOF_BYTES
        ):
            return False
        assert self._db is not None
        self._db.execute("BEGIN IMMEDIATE")
        try:
            row = self._db.execute(
                """SELECT status FROM backup_alert_webhook_inbox
                   WHERE event_id=? AND payload_digest=?""",
                (idempotency_key, payload_digest),
            ).fetchone()
            if row is None or row[0] != "pending":
                self._db.execute("COMMIT")
                return False
            # Independent verifier is the trust boundary. Its errors
            # must NOT be interpreted as successful delivery.
            verified = self._verifier.verified(
                idempotency_key=idempotency_key,
                payload_digest=payload_digest,
                proof=proof,
            )
            if verified is not True:
                self._db.execute("COMMIT")
                return False
            updated = self._db.execute(
                """UPDATE backup_alert_webhook_inbox SET status='delivered'
                   WHERE event_id=? AND payload_digest=? AND status='pending'""",
                (idempotency_key, payload_digest),
            )
            self._db.execute("COMMIT")
            return updated.rowcount == 1
        except BaseException:
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")
            raise
