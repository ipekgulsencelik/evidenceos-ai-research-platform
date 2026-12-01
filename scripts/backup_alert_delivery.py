"""Offline SQLite outbox lease, retry and dead-letter reference.

Only manages synthetic/staging *notification candidates* created by
SQLiteAlertJournal. No external transport, scheduler, credentials,
production data or authenticated backup evidence is accessed.
"""

from __future__ import annotations

import re
import secrets
import sqlite3
from datetime import datetime, timedelta
from typing import Any

from backup_alert_sqlite_journal import _EVENT_ID, _decode_outbox

_TOKEN = re.compile(r"^[a-f0-9]{32}$")
_MAX_ATTEMPTS = 10
_MAX_LEASE_SECONDS = 3600
_MAX_BACKOFF_SECONDS = 3600
_ALLOWED_FAILURES = frozenset(
    {"transient", "rate_limited", "provider_unavailable", "permanent"}
)


def _epoch(now: datetime) -> int:
    if now.tzinfo is None or now.utcoffset() != timedelta(0):
        raise ValueError("Expected an aware UTC clock")
    stamp = int(now.timestamp())
    if stamp < 0:
        raise ValueError("Invalid delivery timestamp")
    return stamp


class SQLiteOutboxDelivery:
    """Caller-owned connection; claim and completion use separate transactions.

    A worker may deliver at least once, NEVER exactly once. The external
    transport must use event_id as the idempotency key.
    """

    def __init__(
        self,
        connection: sqlite3.Connection,
        *,
        max_attempts: int = 3,
        lease_seconds: int = 60,
        retry_seconds: int = 30,
    ) -> None:
        if (
            connection.in_transaction
            or connection.isolation_level is not None
            or type(max_attempts) is not int
            or not 1 <= max_attempts <= _MAX_ATTEMPTS
            or type(lease_seconds) is not int
            or not 1 <= lease_seconds <= _MAX_LEASE_SECONDS
            or type(retry_seconds) is not int
            or not 1 <= retry_seconds <= _MAX_BACKOFF_SECONDS
        ):
            raise ValueError("Invalid isolated outbox connection or delivery policy")
        self.connection = connection
        self.max_attempts = max_attempts
        self.lease_seconds = lease_seconds
        self.retry_seconds = retry_seconds
        connection.execute("PRAGMA busy_timeout=5000")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS backup_alert_delivery (
              event_id TEXT PRIMARY KEY REFERENCES backup_alert_outbox(event_id),
              status TEXT NOT NULL CHECK(status IN ('leased','retry','dead','delivered')),
              attempts INTEGER NOT NULL CHECK(attempts BETWEEN 1 AND 10),
              lease_token TEXT,
              lease_until INTEGER,
              next_attempt_at INTEGER,
              last_failure_code TEXT
            );
            CREATE INDEX IF NOT EXISTS backup_alert_delivery_status
                ON backup_alert_delivery(status, next_attempt_at, lease_until);
            """
        )

    def claim(self, *, now: datetime) -> dict[str, Any] | None:
        """Atomically reserve one candidate; return a fenced lease token."""
        current = _epoch(now)
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            # Expired final leases are terminal; do not retry indefinitely.
            self.connection.execute(
                """UPDATE backup_alert_delivery
                   SET status='dead', lease_token=NULL, lease_until=NULL,
                       next_attempt_at=NULL, last_failure_code='lease_exhausted'
                   WHERE status='leased' AND lease_until<=? AND attempts>=?""",
                (current, self.max_attempts),
            )
            row = self.connection.execute(
                """SELECT o.event_id,o.payload_json,COALESCE(d.attempts,0)
                   FROM backup_alert_outbox AS o
                   LEFT JOIN backup_alert_delivery AS d ON d.event_id=o.event_id
                   WHERE o.acknowledged=0 AND (
                       d.event_id IS NULL
                       OR (d.status='retry' AND d.next_attempt_at<=?
                           AND d.attempts<?)
                       OR (d.status='leased' AND d.lease_until<=?
                           AND d.attempts<?)
                   )
                   ORDER BY o.rowid ASC LIMIT 1""",
                (current, self.max_attempts, current, self.max_attempts),
            ).fetchone()
            if row is None:
                self.connection.execute("COMMIT")
                return None
            event_id, payload, previous_attempts = row
            if not isinstance(event_id, str) or _EVENT_ID.fullmatch(event_id) is None:
                raise ValueError("Corrupted notification candidate identifier")
            candidate = _decode_outbox(payload)
            lease_token = secrets.token_hex(16)
            until = current + self.lease_seconds
            attempts = previous_attempts + 1
            self.connection.execute(
                """INSERT INTO backup_alert_delivery(
                       event_id,status,attempts,lease_token,lease_until,
                       next_attempt_at,last_failure_code)
                   VALUES (?, 'leased', ?, ?, ?, NULL, NULL)
                   ON CONFLICT(event_id) DO UPDATE SET
                       status='leased',attempts=excluded.attempts,
                       lease_token=excluded.lease_token,
                       lease_until=excluded.lease_until,
                       next_attempt_at=NULL,last_failure_code=NULL""",
                (event_id, attempts, lease_token, until),
            )
            self.connection.execute("COMMIT")
            return {
                "idempotency_key": event_id,
                "lease_token": lease_token,
                "attempt": attempts,
                "lease_until": until,
                "candidate": candidate,
            }
        except BaseException:
            if self.connection.in_transaction:
                self.connection.execute("ROLLBACK")
            raise

    def _check_active_lease(
        self, event_id: str, token: str, current: int
    ) -> tuple[int, int] | None:
        if (
            not isinstance(event_id, str)
            or _EVENT_ID.fullmatch(event_id) is None
            or not isinstance(token, str)
            or _TOKEN.fullmatch(token) is None
        ):
            raise ValueError("Invalid notification claim identifiers")
        row = self.connection.execute(
            """SELECT d.attempts,d.lease_until
               FROM backup_alert_delivery d
               JOIN backup_alert_outbox o ON o.event_id=d.event_id
               WHERE d.event_id=? AND d.lease_token=? AND d.status='leased'
                   AND o.acknowledged=0""",
            (event_id, token),
        ).fetchone()
        if row is None or row[1] is None or row[1] <= current:
            return None
        return row[0], row[1]

    def delivered(self, event_id: str, token: str, *, now: datetime) -> bool:
        """Only explicit successful delivery receipt may complete a lease."""
        current = _epoch(now)
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            if self._check_active_lease(event_id, token, current) is None:
                self.connection.execute("COMMIT")
                return False
            row = self.connection.execute(
                "UPDATE backup_alert_outbox SET acknowledged=1 WHERE event_id=? AND acknowledged=0",
                (event_id,),
            )
            if row.rowcount != 1:
                raise ValueError("Notification acknowledgement conflicted")
            self.connection.execute(
                """UPDATE backup_alert_delivery
                   SET status='delivered',lease_token=NULL,lease_until=NULL,
                       next_attempt_at=NULL,last_failure_code=NULL
                   WHERE event_id=?""",
                (event_id,),
            )
            self.connection.execute("COMMIT")
            return True
        except BaseException:
            if self.connection.in_transaction:
                self.connection.execute("ROLLBACK")
            raise

    def failed(
        self, event_id: str, token: str, *, now: datetime, reason: str
    ) -> str:
        """Schedule bounded retry or dead-letter without storing error text."""
        current = _epoch(now)
        if not isinstance(reason, str) or reason not in _ALLOWED_FAILURES:
            raise ValueError("Invalid failure code")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            active = self._check_active_lease(event_id, token, current)
            if active is None:
                self.connection.execute("COMMIT")
                return "stale_lease"
            attempts, _ = active
            if reason == "permanent" or attempts >= self.max_attempts:
                status, next_at = "dead", None
            else:
                status = "retry"
                backoff = min(_MAX_BACKOFF_SECONDS, self.retry_seconds * (2 ** (attempts - 1)))
                next_at = current + backoff
            self.connection.execute(
                """UPDATE backup_alert_delivery
                   SET status=?,lease_token=NULL,lease_until=NULL,
                       next_attempt_at=?,last_failure_code=?
                   WHERE event_id=?""",
                (status, next_at, reason, event_id),
            )
            self.connection.execute("COMMIT")
            return status
        except BaseException:
            if self.connection.in_transaction:
                self.connection.execute("ROLLBACK")
            raise

    def counts(self) -> dict[str, int]:
        """Operational counts only; never include raw payloads or secrets."""
        rows = self.connection.execute(
            """SELECT status,COUNT(*) FROM backup_alert_delivery
               GROUP BY status"""
        ).fetchall()
        result = {status: 0 for status in ("leased", "retry", "dead", "delivered")}
        for status, count in rows:
            if status not in result or type(count) is not int:
                raise ValueError("Corrupted delivery status")
            result[status] = count
        return result
