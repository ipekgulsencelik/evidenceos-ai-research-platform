"""Wiring of academic adapters at the outermost composition boundary."""

from fastapi import Request

from evidenceos.domain.ports.academic import AcademicSearchProvider, CitationMetadataProvider
from evidenceos.infrastructure.providers.crossref import CrossrefCitationAdapter
from evidenceos.infrastructure.providers.openalex import OpenAlexSearchAdapter
from evidenceos.infrastructure.providers.resilient_academic import (
    ResilientAcademicSearch,
    ResilientCitationLookup,
)


def get_search_provider(request: Request) -> AcademicSearchProvider:
    provider = OpenAlexSearchAdapter(
        request.app.state.http_client,
        request.app.state.settings.openalex_api_key,
        deadline_seconds=request.app.state.settings.research_timeout_seconds,
    )
    return ResilientAcademicSearch(
        provider, request.app.state.openalex_breaker, request.app.state.openalex_bulkhead
    )


def get_citation_provider(request: Request) -> CitationMetadataProvider:
    provider = CrossrefCitationAdapter(
        request.app.state.http_client,
        request.app.state.settings.crossref_contact_email,
        deadline_seconds=request.app.state.settings.research_timeout_seconds,
    )
    return ResilientCitationLookup(
        provider, request.app.state.crossref_breaker, request.app.state.crossref_bulkhead
    )
