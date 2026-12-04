"""Bound concurrent provider operations without queueing waiting callers."""

from collections.abc import Awaitable, Callable

from evidenceos.domain.errors import AcademicProviderBusy


class ProviderBulkhead:
    """An event-loop-local, non-queueing concurrency budget.

    Admission and release contain no await. Each instance belongs to one
    event loop; no distributed or cross-thread coordination is implied.
    """

    def __init__(self, *, max_in_flight: int) -> None:
        if type(max_in_flight) is not int or not 1 <= max_in_flight <= 64:
            raise ValueError("Invalid provider concurrency ceiling")
        self._limit = max_in_flight
        self._active = 0

    async def execute[T](self, operation: Callable[[], Awaitable[T]]) -> T:
        if self._active >= self._limit:
            raise AcademicProviderBusy()
        self._active += 1
        try:
            return await operation()
        finally:
            self._active -= 1
