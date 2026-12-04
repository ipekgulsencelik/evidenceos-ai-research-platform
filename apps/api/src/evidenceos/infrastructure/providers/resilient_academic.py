"""Decorate academic provider ports without changing domain contracts."""

from evidenceos.domain.entities.academic import AcademicWork, CitationMetadata
from evidenceos.domain.ports.academic import AcademicSearchProvider, CitationMetadataProvider
from evidenceos.infrastructure.providers.circuit_breaker import CircuitBreaker


class ResilientAcademicSearch:
    def __init__(self, provider: AcademicSearchProvider, breaker: CircuitBreaker) -> None:
        self._provider = provider
        self._breaker = breaker

    async def search(self, query: str, limit: int) -> tuple[AcademicWork, ...]:
        return await self._breaker.execute(lambda: self._provider.search(query, limit))


class ResilientCitationLookup:
    def __init__(self, provider: CitationMetadataProvider, breaker: CircuitBreaker) -> None:
        self._provider = provider
        self._breaker = breaker

    async def lookup(self, doi: str) -> CitationMetadata | None:
        return await self._breaker.execute(lambda: self._provider.lookup(doi))
