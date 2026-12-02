"""Server verification and immutable duplicate semantics."""

from dataclasses import replace
from uuid import UUID, uuid4

import pytest

from evidenceos.application.use_cases.saved_citations import SaveVerifiedCitation
from evidenceos.domain.entities.academic import CitationAuthor, CitationMetadata
from evidenceos.domain.entities.saved_citation import SavedCitation
from evidenceos.domain.errors import InvalidResearchWorkspace

METADATA = CitationMetadata(
    "10.1234/test", "Example title", 2025, "https://doi.org/10.1234/test",
    (CitationAuthor(given_name="Ada", family_name="Example"),),
)


class Provider:
    def __init__(self, metadata: CitationMetadata | None = METADATA) -> None:
        self.metadata = metadata

    async def lookup(self, doi: str) -> CitationMetadata | None:
        return self.metadata


class Repository:
    def __init__(self) -> None:
        self.items: dict[tuple[UUID, str], SavedCitation] = {}

    async def add_if_absent(self, citation: SavedCitation) -> bool:
        key = (citation.project_id, citation.doi)
        if key in self.items:
            return False
        self.items[key] = citation
        return True

    async def get(self, project_id: UUID, doi: str) -> SavedCitation | None:
        return self.items.get((project_id, doi))

    async def list_for_project(
        self, project_id: UUID, *, limit: int = 25
    ) -> list[SavedCitation]:
        return [c for c in self.items.values() if c.project_id == project_id][:limit]

    async def delete(self, project_id: UUID, doi: str) -> bool:
        return self.items.pop((project_id, doi), None) is not None


@pytest.mark.asyncio
async def test_server_verification_and_project_scoped_duplicate() -> None:
    repo = Repository()
    provider = Provider()
    service = SaveVerifiedCitation(provider, repo)
    first, second = uuid4(), uuid4()
    saved = await service.execute(first, "https://doi.org/10.1234/TEST", "Example title")
    provider.metadata = replace(METADATA, publication_year=2026)
    assert await service.execute(first, saved.doi, saved.title) == saved
    other = await service.execute(second, saved.doi, saved.title)
    assert other.publication_year == 2026
    assert other.project_id == second
    assert len(repo.items) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "metadata",
    [
        None,
        replace(METADATA, doi="10.1234/other"),
        replace(METADATA, authors=()),
        replace(METADATA, publication_year=0),
        replace(METADATA, authors=(CitationAuthor(given_name="Ada"),)),
        replace(METADATA, authors=(CitationAuthor(family_name="X" * 501),)),
        replace(METADATA, authors=(CitationAuthor(family_name="A", literal_name="Group"),)),
    ],
)
async def test_rejects_invalid_source_metadata(metadata: CitationMetadata | None) -> None:
    repo = Repository()
    with pytest.raises(InvalidResearchWorkspace):
        await SaveVerifiedCitation(Provider(metadata), repo).execute(
            uuid4(), METADATA.doi, METADATA.title
        )
    assert not repo.items


@pytest.mark.asyncio
@pytest.mark.parametrize("title", ["", "Different title", "Example title.", "X" * 501])
async def test_rejects_nonmatching_or_invalid_title(title: str) -> None:
    repo = Repository()
    with pytest.raises(InvalidResearchWorkspace):
        await SaveVerifiedCitation(Provider(), repo).execute(uuid4(), METADATA.doi, title)
    assert not repo.items
