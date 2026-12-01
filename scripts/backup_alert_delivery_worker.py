"""Provider-neutral, opt-in single-cycle delivery worker (synthetic reference).

No real transport, scheduler, or network code is included. The caller must
inject a transport and a clock. It coordinates the existing SQLite fenced
outbox leases with a result returned by that transport. This is neither
a production notifier nor a production release approval.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from backup_alert_delivery import SQLiteOutboxDelivery

_FAILURES = frozenset(
    {"transient", "rate_limited", "provider_unavailable", "permanent"}
)
_OUTCOMES = _FAILURES | {"confirmed"}


@dataclass(frozen=True)
class TransportResult:
    """An adapter's explicit result; confirmation MUST represent delivery.

    A real provider adapter must validate its authenticated response and
    preserve the caller's idempotency key. No adapter is provided here.
    """

    outcome: str

    def __post_init__(self) -> None:
        if not isinstance(self.outcome, str) or self.outcome not in _OUTCOMES:
            raise ValueError("Invalid transport outcome")


class AlertTransport(Protocol):
    """Interface for an externally reviewed delivery adapter."""

    def submit(
        self, *, idempotency_key: str, candidate: Mapping[str, object]
    ) -> TransportResult: ...


class DisabledTransport:
    """Safe default implementation: never contacts a network or confirms."""

    def submit(
        self, *, idempotency_key: str, candidate: Mapping[str, object]
    ) -> TransportResult:
        del idempotency_key, candidate
        return TransportResult("provider_unavailable")


class AlertDeliveryWorker:
    """Run exactly one delivery candidate; never launch background activity."""

    def __init__(
        self,
        journal: SQLiteOutboxDelivery,
        *,
        transport: AlertTransport,
        clock: Callable[[], datetime],
    ) -> None:
        self._journal = journal
        self._transport = transport
        self._clock = clock

    def run_once(self) -> str:
        """Return a static outcome, never an input string or provider error.

        A failed transport call becomes a safe retry/dead-letter code.
        SQLite errors and clock/lease errors are not hidden: the caller
        must fail closed and report monitor unavailability independently.
        """
        claim = self._journal.claim(now=self._clock())
        if claim is None:
            return "idle"

        event_id: str = claim["idempotency_key"]
        lease_token: str = claim["lease_token"]
        candidate: dict[str, object] = claim["candidate"]
        try:
            receipt = self._transport.submit(
                idempotency_key=event_id, candidate=candidate.copy()
            )
        except Exception:
            # No traceback, auth token, URL, provider response or message
            # is persisted. Unknown failures are treated as unavailable.
            receipt = TransportResult("provider_unavailable")
        if not isinstance(receipt, TransportResult):
            receipt = TransportResult("provider_unavailable")

        finished_at = self._clock()
        if receipt.outcome == "confirmed":
            return (
                "delivered"
                if self._journal.delivered(event_id, lease_token, now=finished_at)
                else "stale_lease"
            )
        return self._journal.failed(
            event_id,
            lease_token,
            now=finished_at,
            reason=receipt.outcome,
        )
