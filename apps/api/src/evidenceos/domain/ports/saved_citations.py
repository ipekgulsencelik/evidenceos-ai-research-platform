"""Project-scoped citation persistence contract; transaction owned by caller."""

from typing import Protocol
from uuid import UUID

from evidenceos.domain.entities.saved_citation import SavedCitation


class SavedCitationRepository(Protocol):
    async def add_if_absent(self, citation: SavedCitation) -> bool: ...

    async def get(self, project_id: UUID, doi: str) -> SavedCitation | None: ...

    async def list_for_project(
        self, project_id: UUID, *, limit: int = 25
    ) -> list[SavedCitation]: ...

    async def delete(self, project_id: UUID, doi: str) -> bool: ...

    async def refresh(
        self, expected: SavedCitation, candidate: SavedCitation
    ) -> SavedCitation: ...

    async def history(self, project_id: UUID, doi: str) -> list[SavedCitation]: ...
