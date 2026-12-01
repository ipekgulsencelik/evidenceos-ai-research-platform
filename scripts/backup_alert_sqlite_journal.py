"""SQLite-only reference for atomic alert lifecycle state and local outbox.

Not a production monitor. The caller supplies the SQLite connection.
This module never opens a file, schedules a check, touches EvidenceOS
databases, or sends messages. State and candidate messages are committed
atomically to eliminate duplicate enqueues by concurrent local workers.

A real notifier still needs delivery acknowledgment, retries, access
control, authenticated evidence and provider-specific operations.
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
from datetime import datetime
from typing import Any

from backup_alert_lifecycle import advance_lifecycle, validate_prior_state
from backup_recovery_alert_decision import SEVERITY

OUTBOX_ACTIONS = frozenset(
    {"raise", "update", "escalate", "remind", "reopen", "recovery_candidate"}
)
_OUTBOX_KEYS = frozenset(
    {"event", "action", "release_decision", "assurance", "severity", "families", "reason_codes"}
)
_EVENT_ID = re.compile(r"^[a-f0-9]{32}$")
_REASON = re.compile(r"^[a-z_]{2,32}(?:\.[a-z_]{2,48}){1,5}$")
_MAX_PENDING = 100


def _serialize(record: object) -> str:
    return json.dumps(record, separators=(",", ":"), sort_keys=True, ensure_ascii=True)


def _decode_outbox(payload: str) -> dict[str, Any]:
    """Reject unexpected persisted content instead of echoing it to a consumer."""
    try:
        item = json.loads(payload)
    except (TypeError, ValueError) as exc:
        raise ValueError("Corrupted outbox record") from exc
    if not isinstance(item, dict) or set(item) != _OUTBOX_KEYS:
        raise ValueError("Corrupted outbox record")
    action, severity = item.get("action"), item.get("severity")
    if (
        item.get("event") != "evidenceos.backup.alert.notification_candidate"
        or not isinstance(action, str)
        or action not in OUTBOX_ACTIONS
        or item.get("release_decision") != "block_release"
        or item.get("assurance") != "self_reported_untrusted"
        or not isinstance(severity, str)
        or severity not in {"critical", "warning", "none"}
    ):
        raise ValueError("Corrupted outbox record")
    families, reasons = item.get("families"), item.get("reason_codes")
    if (
        not isinstance(families, list)
        or len(families) > len(SEVERITY)
        or not all(isinstance(x, str) and x in SEVERITY for x in families)
        or len(families) != len(set(families))
        or not isinstance(reasons, list)
        or len(reasons) > 50
        or not all(isinstance(x, str) and _REASON.fullmatch(x) for x in reasons)
        or len(reasons) != len(set(reasons))
    ):
        raise ValueError("Corrupted outbox record")
    if action == "recovery_candidate":
        # A recovery candidate is unverified, never an incident resolution.
        if families or reasons or severity != "none":
            raise ValueError("Corrupted recovery candidate")
    elif not families or not reasons or severity == "none":
        raise ValueError("Corrupted firing candidate")
    return item


class SQLiteAlertJournal:
    """Single-file SQLite reference with durable state and queued decisions.

    Supply a connection to a *dedicated test/staging database*, not the
    EvidenceOS application database. Multiple connections may safely
    compete through BEGIN IMMEDIATE; busy writers fail closed.
    """

    def __init__(self, connection: sqlite3.Connection) -> None:
        if connection.in_transaction:
            raise ValueError("Journal connection must not have an active transaction")
        self.connection = connection
        self.connection.execute("PRAGMA busy_timeout=5000")
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS backup_alert_state (
                singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                state_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS backup_alert_outbox (
                event_id TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                acknowledged INTEGER NOT NULL DEFAULT 0
                    CHECK(acknowledged IN (0,1))
            );
            """
        )

    def evaluate(
        self, policy: object, evidence: object, *, now: datetime
    ) -> dict[str, Any]:
        """Atomically update the state and enqueue one candidate event.

        Suppressed/held/no-alert actions do not enqueue anything. No
        untrusted source content is persisted, only fixed fields.
        """
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            row = self.connection.execute(
                "SELECT state_json FROM backup_alert_state WHERE singleton = 1"
            ).fetchone()
            if row is None:
                prior = None
            else:
                try:
                    prior = json.loads(row[0])
                except (TypeError, ValueError) as exc:
                    raise ValueError("Corrupted lifecycle state") from exc
            result = advance_lifecycle(policy, evidence, prior, now=now)
            validate_prior_state(result["state"], now=now)
            self.connection.execute(
                """INSERT INTO backup_alert_state(singleton,state_json) VALUES (1,?)
                   ON CONFLICT(singleton) DO UPDATE SET state_json=excluded.state_json""",
                (_serialize(result["state"]),),
            )
            action = result["action"]
            outbox_id = None
            if action in OUTBOX_ACTIONS:
                candidate = {
                    "event": "evidenceos.backup.alert.notification_candidate",
                    "action": action,
                    "release_decision": "block_release",
                    "assurance": "self_reported_untrusted",
                    "severity": result["severity"],
                    "families": result["families"],
                    "reason_codes": result["reason_codes"],
                }
                # Verify that a future code change cannot accidentally
                # persist a new, unbounded or sensitive payload field.
                _decode_outbox(_serialize(candidate))
                outbox_id = secrets.token_hex(16)
                self.connection.execute(
                    "INSERT INTO backup_alert_outbox(event_id,payload_json) VALUES (?,?)",
                    (outbox_id, _serialize(candidate)),
                )
            self.connection.execute("COMMIT")
            return {"lifecycle": result, "outbox_id": outbox_id}
        except BaseException:
            if self.connection.in_transaction:
                self.connection.execute("ROLLBACK")
            raise

    def pending(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """List unacknowledged notification candidates (never send them)."""
        if type(limit) is not int or not 1 <= limit <= _MAX_PENDING:
            raise ValueError("Invalid pending limit")
        rows = self.connection.execute(
            """SELECT event_id,payload_json FROM backup_alert_outbox
               WHERE acknowledged=0 ORDER BY rowid ASC LIMIT ?""",
            (limit,),
        ).fetchall()
        result = []
        for event_id, payload in rows:
            if not isinstance(event_id, str) or _EVENT_ID.fullmatch(event_id) is None:
                raise ValueError("Corrupted outbox identifier")
            result.append({"idempotency_key": event_id, "candidate": _decode_outbox(payload)})
        return result

    def acknowledge(self, event_id: str) -> bool:
        """Mark a candidate as delivered only on explicit caller confirmation.

        A future delivery service must use idempotency_key on retries:
        delivery before an ack followed by a crash may be repeated.
        """
        if not isinstance(event_id, str) or _EVENT_ID.fullmatch(event_id) is None:
            raise ValueError("Invalid outbox identifier")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            result = self.connection.execute(
                """UPDATE backup_alert_outbox SET acknowledged=1
                   WHERE event_id=? AND acknowledged=0""",
                (event_id,),
            )
            self.connection.execute("COMMIT")
            return result.rowcount == 1
        except BaseException:
            if self.connection.in_transaction:
                self.connection.execute("ROLLBACK")
            raise
