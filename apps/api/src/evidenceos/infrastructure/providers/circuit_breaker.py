"""Independent provider failure isolation for one asynchronous API process."""

import math
from collections.abc import Awaitable, Callable
from time import monotonic

from evidenceos.domain.errors import (
    AcademicProviderCircuitOpen,
    AcademicProviderDataError,
    AcademicProviderError,
)


class CircuitBreaker:
    """Consecutive provider-health failures, cooldown and one half-open probe.

    Only ``AcademicProviderError`` that is not an ``AcademicProviderDataError``
    counts as a failure. A data error means the provider answered, so it is
    recorded like a success: a single user's unusable input can neither trip
    the circuit for everyone nor strand a half-open probe.

    State transitions contain no await: a shared instance belongs to one event
    loop. Epochs prevent requests admitted before a trip from changing newer
    state. No retries, background tasks, or provider response caching.
    """

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if type(failure_threshold) is not int or not 1 <= failure_threshold <= 100:
            raise ValueError("Invalid circuit failure threshold")
        if not math.isfinite(cooldown_seconds) or not 1 <= cooldown_seconds <= 3600:
            raise ValueError("Invalid circuit cooldown")
        self._threshold = failure_threshold
        self._cooldown = cooldown_seconds
        self._clock = clock
        self._failures = 0
        self._epoch = 0
        self._open_until: float | None = None
        self._probing = False

    def _trip(self) -> None:
        self._epoch += 1
        self._open_until = self._clock() + self._cooldown
        self._probing = False
        self._failures = 0

    def _admit(self) -> int:
        if self._open_until is not None:
            remaining = self._open_until - self._clock()
            if remaining > 0 or self._probing:
                raise AcademicProviderCircuitOpen(max(1, math.ceil(remaining)))
            self._probing = True
        return self._epoch

    def _record_response(self, epoch: int) -> None:
        if epoch == self._epoch:
            self._failures = 0
            if self._probing:
                self._epoch += 1
                self._open_until = None
                self._probing = False

    async def execute[T](self, operation: Callable[[], Awaitable[T]]) -> T:
        epoch = self._admit()
        try:
            result = await operation()
        except AcademicProviderDataError:
            self._record_response(epoch)
            raise
        except AcademicProviderError:
            if epoch == self._epoch:
                self._failures += 1
                if self._probing or self._failures >= self._threshold:
                    self._trip()
            raise
        except BaseException:
            # Cancellation/configuration/programming failures are not provider
            # failures, but an abandoned probe must never strand the circuit.
            if epoch == self._epoch and self._probing:
                self._trip()
            raise
        else:
            self._record_response(epoch)
            return result
