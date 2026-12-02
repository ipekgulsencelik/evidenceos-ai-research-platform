"""Revalidate bibliographic identity on the server before any persistence."""

from uuid import UUID

from evidenceos.application.use_cases.academic import VerifyCitation
from evidenceos.domain.entities.saved_citation import SavedCitation
from evidenceos.domain.errors import InvalidResearchWorkspace
from evidenceos.domain.ports.academic import CitationMetadataProvider
from evidenceos.domain.ports.saved_citations import SavedCitationRepository


class SaveVerifiedCitation:
    def __init__(
        self, provider: CitationMetadataProvider, repository: SavedCitationRepository
    ) -> None:
        self._provider = provider
        self._repository = repository

    async def execute(self, project_id: UUID, doi: str, expected_title: str) -> SavedCitation:
        if not expected_title.strip() or len(expected_title) > 500:
            raise InvalidResearchWorkspace("An explicit title of up to 500 characters is required")
        check = await VerifyCitation(self._provider).execute(doi, expected_title)
        citation = SavedCitation.from_verified(project_id, check)
        if await self._repository.add_if_absent(citation):
            return citation
        existing = await self._repository.get(project_id, citation.doi)
        if existing is None:
            raise InvalidResearchWorkspace("Citation changed concurrently; retry")
        # A duplicate never silently overwrites a previously saved snapshot.
        return existing
